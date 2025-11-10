#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <output-dir> [comma-separated-hosts]" >&2
  exit 1
fi

OUT_DIR="$1"
HOST_LIST="${2:-${TLS_DOMAINS:-gateway.local,localhost}}"

IFS=',' read -ra SAN_HOSTS <<<"${HOST_LIST}"
if [[ ${#SAN_HOSTS[@]} -eq 0 ]]; then
  echo "No hostnames provided for certificate generation" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"

CA_KEY="$OUT_DIR/ca.key"
CA_CERT="$OUT_DIR/ca.crt"
SRV_KEY="$OUT_DIR/tls.key"
SRV_CERT="$OUT_DIR/tls.crt"
SRV_CSR="$OUT_DIR/server.csr"
EXT_FILE="$OUT_DIR/openssl-ext.cnf"
CN="${TLS_COMMON_NAME:-${SAN_HOSTS[0]}}"

SAN_ENTRIES=()
for host in "${SAN_HOSTS[@]}"; do
  host_trimmed="$(echo "$host" | xargs)"
  if [[ -z "$host_trimmed" ]]; then
    continue
  fi
  if [[ "$host_trimmed" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    SAN_ENTRIES+=("IP:${host_trimmed}")
  else
    SAN_ENTRIES+=("DNS:${host_trimmed}")
  fi
done

if [[ ${#SAN_ENTRIES[@]} -eq 0 ]]; then
  echo "Failed to derive SAN entries from ${HOST_LIST}" >&2
  exit 1
fi
SAN_LINE=$(IFS=','; echo "${SAN_ENTRIES[*]}")

if [[ ! -f "$CA_CERT" ]]; then
  echo "Creating development CA..."
  openssl req -x509 -nodes -days 3650 -newkey rsa:4096 \
    -keyout "$CA_KEY" \
    -out "$CA_CERT" \
    -subj "/CN=codex-gateway-dev"
fi

echo "Creating server certificate signed by dev CA (CN=${CN}, SAN=${SAN_LINE})"
openssl req -new -nodes -newkey rsa:4096 \
  -keyout "$SRV_KEY" \
  -out "$SRV_CSR" \
  -subj "/CN=${CN}"

cat >"$EXT_FILE" <<EOF
subjectAltName=${SAN_LINE}
extendedKeyUsage=serverAuth
EOF

openssl x509 -req -in "$SRV_CSR" \
  -CA "$CA_CERT" -CAkey "$CA_KEY" -CAcreateserial \
  -out "$SRV_CERT" -days 825 -extfile "$EXT_FILE"

rm -f "$SRV_CSR" "$EXT_FILE"

echo "Certificates written to $OUT_DIR (hosts: ${HOST_LIST})"
