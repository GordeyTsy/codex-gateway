#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_NAME="${PROJECT_NAME:-codex-gateway-e2e}"
COMPOSE_EMULATOR="${ROOT_DIR}/codex-workspace-emulator/docker-compose.yml"
COMPOSE_E2E="${ROOT_DIR}/tests/e2e/docker-compose.yml"
RUNTIME_DIR="${ROOT_DIR}/tests/e2e/.runtime"
CERT_DIR="${RUNTIME_DIR}/certs"
CONFIG_PATH="${RUNTIME_DIR}/gateway.yaml"

mkdir -p "${RUNTIME_DIR}" "${CERT_DIR}"

cleanup() {
  docker compose --project-name "${PROJECT_NAME}" -f "${COMPOSE_E2E}" down --remove-orphans >/dev/null 2>&1 || true
  docker compose --project-name "${PROJECT_NAME}" -f "${COMPOSE_EMULATOR}" down --remove-orphans >/dev/null 2>&1 || true
}

if [ "${KEEP_E2E_STACK:-0}" != "1" ]; then
  trap cleanup EXIT
fi

echo "[e2e] Generating dev certificates..."
"${ROOT_DIR}/scripts/generate-dev-certs.sh" "${CERT_DIR}"

# Re-issue server cert for gateway-e2e.local
openssl req -new -nodes -newkey rsa:4096 \
  -keyout "${CERT_DIR}/tls.key" \
  -out "${CERT_DIR}/server.csr" \
  -subj "/CN=gateway-e2e.local"

cat >"${CERT_DIR}/openssl-ext.cnf" <<EOF
subjectAltName=DNS:gateway-e2e.local,DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth
EOF

openssl x509 -req -in "${CERT_DIR}/server.csr" \
  -CA "${CERT_DIR}/ca.crt" -CAkey "${CERT_DIR}/ca.key" -CAcreateserial \
  -out "${CERT_DIR}/tls.crt" -days 365 -extfile "${CERT_DIR}/openssl-ext.cnf"

rm -f "${CERT_DIR}/server.csr" "${CERT_DIR}/openssl-ext.cnf"

TOKEN="$(python3 - <<'PY'
import secrets
print(secrets.token_urlsafe(24))
PY
)"

cat >"${CONFIG_PATH}" <<EOF
listen: 0.0.0.0:8443
tls:
  cert_file: /etc/codex-gateway/tls/tls.crt
  key_file: /etc/codex-gateway/tls/tls.key
defaults:
  idle_timeout_seconds: 60
  max_tunnels_per_token: 4
tokens:
  - name: e2e
    secret: ${TOKEN}
    allow:
      - echo.default.svc.cluster.local:8080
      - redis.default.svc.cluster.local:6379
EOF

echo "[e2e] Building gateway image..."
docker build -t codex-gateway:test -f "${ROOT_DIR}/deploy/Dockerfile" "${ROOT_DIR}" >/dev/null

export HOST_REPO="${HOST_REPO:-${ROOT_DIR}}"
export HOST_REPO_NAME="${HOST_REPO_NAME:-$(basename "${ROOT_DIR}")}"

echo "[e2e] Bootstrapping emulator proxy..."
docker compose --project-name "${PROJECT_NAME}" -f "${COMPOSE_EMULATOR}" up -d proxy >/dev/null

PROXY_CONTAINER="${PROJECT_NAME}-proxy-1"
docker cp "${CERT_DIR}/ca.crt" "${PROXY_CONTAINER}:/usr/local/share/ca-certificates/codex-gateway-dev.crt"
docker exec "${PROXY_CONTAINER}" update-ca-certificates >/dev/null
CERTIFI_PATH="$(docker exec "${PROXY_CONTAINER}" python3 -c 'import certifi; print(certifi.where())')"
docker cp "${CERT_DIR}/ca.crt" "${PROXY_CONTAINER}:/tmp/codex-gateway-ca.crt"
docker exec "${PROXY_CONTAINER}" /bin/sh -c "cat /tmp/codex-gateway-ca.crt >> \"${CERTIFI_PATH}\""

export E2E_NETWORK="${PROJECT_NAME}_internet"
export GATEWAY_CONFIG="${CONFIG_PATH}"
export CERTS_DIR="${CERT_DIR}"

echo "[e2e] Starting gateway + sample services..."
docker compose --project-name "${PROJECT_NAME}" -f "${COMPOSE_E2E}" up -d >/dev/null

echo "[e2e] Waiting for gateway health..."
for _ in {1..20}; do
  if docker run --rm --network "${E2E_NETWORK}" curlimages/curl:8.11.1 \
      curl -sk https://gateway-e2e.local:8443/healthz >/dev/null; then
    break
  fi
  sleep 2
done

echo "[e2e] Running workspace tests via emulator..."
docker compose --project-name "${PROJECT_NAME}" -f "${COMPOSE_EMULATOR}" run --rm \
  -e CODEX_GATEWAY_URL="https://gateway-e2e.local:8443" \
  -e CODEX_GATEWAY_TOKEN="${TOKEN}" \
  -e CODEX_SKIP_SUBMODULES=1 \
  workspace \
  bash -lc "pip install -e . >/dev/null && python tests/e2e/workspace_gateway_test.py"

echo "[e2e] Verifying host-side port forwarding..."
docker run --rm \
  --network "${E2E_NETWORK}" \
  -e GATEWAY_URL="https://gateway-e2e.local:8443" \
  -e GATEWAY_TOKEN="${TOKEN}" \
  -e GATEWAY_CA="/certs/ca.crt" \
  -v "${ROOT_DIR}":/project \
  -v "${CERT_DIR}":/certs:ro \
  -w /project python:3.12 \
  bash -lc "pip install -e . >/dev/null && python tests/e2e/host_port_forward_test.py"

echo "[e2e] Completed successfully."
