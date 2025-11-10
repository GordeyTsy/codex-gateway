#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-${ROOT_DIR}/scripts/.env.codex-workspace}"
STATE_BASE="${ROOT_DIR}/.codex-gateway"
mkdir -p "${STATE_BASE}"
STATE_FILE="${STATE_BASE}/install.state"

log() {
  printf '[setup] %s\n' "$*" >&2
}

abort() {
  log "ERROR: $*"
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || abort "Required command '$1' is missing"
}

load_env() {
  [[ -f "${ENV_FILE}" ]] || abort "Env file ${ENV_FILE} not found. Copy scripts/.env.codex-workspace.example"
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
}

prompt_cleanup() {
  if [[ ! -f "${STATE_FILE}" ]]; then
    return
  fi
  log "Existing installation detected: $(cat "${STATE_FILE}")"
  read -r -p "Do you want to remove it and continue? [y/N] " answer
  case "${answer}" in
    [Yy]*)
      cleanup_previous
      ;;
    *)
      abort "Aborting per user request."
      ;;
  esac
}

cleanup_previous() {
  if [[ ! -f "${STATE_FILE}" ]]; then
    return
  fi
  MODE="$(grep '^MODE=' "${STATE_FILE}" | cut -d= -f2)"
  case "${MODE}" in
    compose)
      compose_file="$(grep '^COMPOSE_FILE=' "${STATE_FILE}" | cut -d= -f2)"
      compose_project="$(grep '^COMPOSE_PROJECT=' "${STATE_FILE}" | cut -d= -f2)"
      if [[ -n "${compose_file}" && -f "${compose_file}" ]]; then
        log "Stopping existing Docker Compose deployment (${compose_project})"
        if command -v docker-compose >/dev/null 2>&1; then
          docker-compose -p "${compose_project}" -f "${compose_file}" down --remove-orphans || true
        else
          docker compose -p "${compose_project}" -f "${compose_file}" down --remove-orphans || true
        fi
      fi
      ;;
    kubernetes)
      kube_manifest="$(grep '^KUBE_MANIFEST=' "${STATE_FILE}" | cut -d= -f2)"
      kube_namespace="$(grep '^KUBE_NAMESPACE=' "${STATE_FILE}" | cut -d= -f2)"
      if [[ -n "${kube_manifest}" && -f "${kube_manifest}" ]]; then
        log "Removing Kubernetes resources in namespace ${kube_namespace}"
        kubectl delete -f "${kube_manifest}" --ignore-not-found
        kubectl delete secret codex-gateway-config codex-gateway-tls -n "${kube_namespace}" --ignore-not-found
        kubectl delete namespace "${kube_namespace}" --ignore-not-found
      fi
      ;;
    *)
      log "Unknown mode recorded in state file; skipping cleanup"
      ;;
  esac
  rm -f "${STATE_FILE}"
}

build_image_if_needed() {
  if [[ "${BUILD_GATEWAY_IMAGE:-false}" == "true" ]]; then
    log "Building gateway image ${GATEWAY_IMAGE} (Dockerfile: ${DOCKERFILE_ABS})"
    docker build -t "${GATEWAY_IMAGE}" -f "${DOCKERFILE_ABS}" "${ROOT_DIR}"
    if [[ -n "${REGISTRY_PREFIX}" ]]; then
      docker tag "${GATEWAY_IMAGE}" "${IMAGE_REF}"
      log "Pushing image ${IMAGE_REF}"
      docker push "${IMAGE_REF}"
    fi
  fi
}

ensure_config_path() {
  [[ -f "${GATEWAY_CONFIG}" ]] || abort "Gateway config ${GATEWAY_CONFIG} not found."
}

resolve_path() {
  python3 - <<'PY' "$1"
import os, sys
print(os.path.abspath(sys.argv[1]))
PY
}

install_compose() {
  require_cmd docker
  if command -v docker-compose >/dev/null 2>&1; then
    compose_cmd=(docker-compose)
  else
    require_cmd docker
    compose_cmd=(docker compose)
  fi
  COMPOSE_FILE="${STATE_BASE}/docker-compose.generated.yml"
  mkdir -p "$(dirname "${COMPOSE_FILE}")"

  cat >"${COMPOSE_FILE}" <<EOF
services:
  gateway:
    image: ${IMAGE_REF}
    restart: unless-stopped
    command: ["codex-gateway-server","--config","/etc/codex-gateway/gateway.yaml"]
    ports:
      - "${COMPOSE_TLS_PORT:-32443}:8443"
    volumes:
      - ${GATEWAY_CONFIG_ABS}:/etc/codex-gateway/gateway.yaml:ro
      - ${TLS_CERT_ABS}:/etc/codex-gateway/tls/tls.crt:ro
      - ${TLS_KEY_ABS}:/etc/codex-gateway/tls/tls.key:ro
EOF

  log "Starting Docker Compose stack (${COMPOSE_PROJECT})"
  "${compose_cmd[@]}" -p "${COMPOSE_PROJECT:-codex-gateway}" -f "${COMPOSE_FILE}" up -d --remove-orphans

  cat >"${STATE_FILE}" <<EOF
MODE=compose
COMPOSE_PROJECT=${COMPOSE_PROJECT:-codex-gateway}
COMPOSE_FILE=${COMPOSE_FILE}
TIMESTAMP=$(date -Iseconds)
EOF
}

install_kubernetes() {
  require_cmd kubectl
  kubectl config current-context >/dev/null || abort "kubectl not configured"

  kubectl get namespace "${KUBE_NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${KUBE_NAMESPACE}"

  log "Applying secrets to namespace ${KUBE_NAMESPACE}"
  kubectl -n "${KUBE_NAMESPACE}" delete secret codex-gateway-config codex-gateway-tls >/dev/null 2>&1 || true
  kubectl -n "${KUBE_NAMESPACE}" create secret generic codex-gateway-config \
    --from-file=gateway.yaml="${GATEWAY_CONFIG_ABS}"
  kubectl -n "${KUBE_NAMESPACE}" create secret tls codex-gateway-tls \
    --cert="${TLS_CERT_ABS}" \
    --key="${TLS_KEY_ABS}"

  KUBE_MANIFEST="${STATE_BASE}/gateway.k8s.yaml"
  cat >"${KUBE_MANIFEST}" <<EOF
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ${KUBE_DEPLOYMENT_NAME}
  namespace: ${KUBE_NAMESPACE}
spec:
  replicas: 1
  selector:
    matchLabels:
      app: codex-gateway
  template:
    metadata:
      labels:
        app: codex-gateway
    spec:
      nodeSelector:
        kubernetes.io/hostname: ${KUBE_NODE_NAME}
      containers:
        - name: gateway
          image: ${IMAGE_REF}
          args: ["codex-gateway-server","--config","/etc/codex-gateway/gateway.yaml"]
          ports:
            - containerPort: 8443
              name: https
          volumeMounts:
            - name: config
              mountPath: /etc/codex-gateway/gateway.yaml
              subPath: gateway.yaml
            - name: tls
              mountPath: /etc/codex-gateway/tls
      volumes:
        - name: config
          secret:
            secretName: codex-gateway-config
        - name: tls
          secret:
            secretName: codex-gateway-tls
---
apiVersion: v1
kind: Service
metadata:
  name: codex-gateway
  namespace: ${KUBE_NAMESPACE}
spec:
  type: NodePort
  selector:
    app: codex-gateway
  ports:
    - name: https
      port: 8443
      targetPort: https
      protocol: TCP
      nodePort: ${KUBE_HTTPS_NODEPORT}
EOF

  log "Applying Kubernetes manifest"
  kubectl apply -f "${KUBE_MANIFEST}"
  kubectl -n "${KUBE_NAMESPACE}" rollout status deploy/"${KUBE_DEPLOYMENT_NAME}"

  cat >"${STATE_FILE}" <<EOF
MODE=kubernetes
KUBE_NAMESPACE=${KUBE_NAMESPACE}
KUBE_MANIFEST=${KUBE_MANIFEST}
TIMESTAMP=$(date -Iseconds)
EOF
}

print_summary() {
  WORKSPACE_URL="${PUBLIC_URL:-https://<host>:${COMPOSE_TLS_PORT:-32443}}"
  cat <<EOF

Deployment summary
------------------
Mode: ${INSTALL_MODE}
Image (logical): ${GATEWAY_IMAGE}
Image (deployed): ${IMAGE_REF}
Config: ${GATEWAY_CONFIG_ABS}
TLS cert: ${TLS_CERT_ABS}
TLS key: ${TLS_KEY_ABS}
CA bundle: ${CA_BUNDLE}
Public URL (informational): ${WORKSPACE_URL}

KeenDNS hints:
  HTTPS endpoint: ${KEENDNS_HTTPS_URL:-n/a}
  Backend protocol: ${KEENDNS_BACKEND_PROTOCOL:-https}
  Backend port: ${KEENDNS_BACKEND_PORT:-${COMPOSE_TLS_PORT:-32443}}

Codex workspace checklist:
  1. Generate per-user tokens:
       codex-gateway-admin create --config ${GATEWAY_CONFIG_ABS} --name <user> --allow "<service>:<port>"
  2. Add secrets/env vars inside the workspace:
       CODEX_GATEWAY_TOKEN=<token from step 1>
       CODEX_GATEWAY_URL=${WORKSPACE_URL}
       CODEX_GATEWAY_TARGET=<service>:<port>
       CODEX_GATEWAY_LISTEN=127.0.0.1:9000
       CODEX_GATEWAY_CA_FILE=$(basename "${CA_BUNDLE}")  (upload ${CA_BUNDLE})
  3. Ensure codex-workspace-scripts/setup-script.sh and setup-from-cache-script.sh remain in the repo (they install deps + run smoke tests automatically).

EOF
}

load_env
REGISTRY_PREFIX="${IMAGE_REGISTRY:-}"
if [[ -n "${REGISTRY_PREFIX}" && "${REGISTRY_PREFIX}" != */ ]]; then
  REGISTRY_PREFIX="${REGISTRY_PREFIX}/"
fi
if [[ -n "${REGISTRY_PREFIX}" ]]; then
  IMAGE_REF="${REGISTRY_PREFIX}${GATEWAY_IMAGE}"
else
  IMAGE_REF="${GATEWAY_IMAGE}"
fi

ensure_config_path
GATEWAY_CONFIG_ABS="$(resolve_path "${GATEWAY_CONFIG}")"
TLS_CERT_ABS="$(resolve_path "${TLS_CERT}")"
TLS_KEY_ABS="$(resolve_path "${TLS_KEY}")"
CERT_DIR="$(dirname "${TLS_CERT_ABS}")"
CA_BUNDLE="${CERT_DIR}/ca.crt"
DOCKERFILE_ABS="$(resolve_path "${GATEWAY_DOCKERFILE:-${ROOT_DIR}/deploy/Dockerfile}")"

generate_certs_if_needed() {
  if [[ -f "${TLS_CERT_ABS}" && -f "${TLS_KEY_ABS}" ]]; then
    log "TLS material found (${TLS_CERT_ABS})"
    return
  fi
  log "TLS files not found, generating dev certificates for ${TLS_DOMAINS:-gateway.local}"
  mkdir -p "${CERT_DIR}"
  "${ROOT_DIR}/scripts/generate-dev-certs.sh" "${CERT_DIR}" "${TLS_DOMAINS:-gateway.local,localhost}"
  if [[ "${TLS_CERT_ABS}" != "${CERT_DIR}/tls.crt" ]]; then
    cp "${CERT_DIR}/tls.crt" "${TLS_CERT_ABS}"
  fi
  if [[ "${TLS_KEY_ABS}" != "${CERT_DIR}/tls.key" ]]; then
    cp "${CERT_DIR}/tls.key" "${TLS_KEY_ABS}"
  fi
}

generate_certs_if_needed
build_image_if_needed
prompt_cleanup

case "${INSTALL_MODE}" in
  compose)
    install_compose
    ;;
  kubernetes)
    install_kubernetes
    ;;
  *)
    abort "Unknown INSTALL_MODE=${INSTALL_MODE}"
    ;;
esac

print_summary
