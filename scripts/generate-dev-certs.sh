#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <output-dir>"
  exit 1
fi

OUT_DIR="$1"
mkdir -p "$OUT_DIR"

CA_KEY="$OUT_DIR/ca.key"
CA_CERT="$OUT_DIR/ca.crt"
SRV_KEY="$OUT_DIR/tls.key"
SRV_CERT="$OUT_DIR/tls.crt"
SRV_CSR="$OUT_DIR/server.csr"

if [[ ! -f "$CA_CERT" ]]; then
  echo "Creating development CA..."
  openssl req -x509 -nodes -days 3650 -newkey rsa:4096 \
    -keyout "$CA_KEY" \
    -out "$CA_CERT" \
    -subj "/CN=codex-gateway-dev"
fi

echo "Creating server certificate signed by dev CA..."
openssl req -new -nodes -newkey rsa:4096 \
  -keyout "$SRV_KEY" \
  -out "$SRV_CSR" \
  -subj "/CN=gateway.local"

cat >"$OUT_DIR/openssl-ext.cnf" <<EOF
subjectAltName=DNS:gateway.local,DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth
EOF

openssl x509 -req -in "$SRV_CSR" \
  -CA "$CA_CERT" -CAkey "$CA_KEY" -CAcreateserial \
  -out "$SRV_CERT" -days 825 -extfile "$OUT_DIR/openssl-ext.cnf"

rm -f "$SRV_CSR" "$OUT_DIR/openssl-ext.cnf"

echo "Certificates written to $OUT_DIR"
