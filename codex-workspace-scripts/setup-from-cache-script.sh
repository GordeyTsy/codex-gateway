#!/usr/bin/env bash
set -euo pipefail

log() {
  printf '[codex-cache] %s\n' "$*" >&2
}

CLONE_DIR="${CODEX_GATEWAY_DIR:-/workspace/codex-gateway}"
PYTHON_BIN="${CODEX_GATEWAY_PYTHON:-python3}"
VENV_PATH="${CODEX_GATEWAY_VENV:-${CLONE_DIR}/.venv}"

if [[ ! -d "${CLONE_DIR}" ]]; then
  log "Repository directory ${CLONE_DIR} not found. Run setup-script.sh first."
  exit 1
fi

cd "${CLONE_DIR}"

if [[ ! -d "${VENV_PATH}" ]]; then
  log "Virtualenv ${VENV_PATH} missing, creating a new one"
  ${PYTHON_BIN} -m venv "${VENV_PATH}"
fi

# shellcheck disable=SC1090
source "${VENV_PATH}/bin/activate"
pip install --upgrade pip
pip install -e ".[test]"

log "Re-running test suite from cached environment"
pytest

log "Executing network smoke checks"
if curl -fsS --max-time 10 http://ipinfo.io >/tmp/ipinfo.json; then
  log "HTTP request to ipinfo.io succeeded"
else
  log "HTTP request to ipinfo.io blocked (likely due to workspace HTTPS policy)"
fi

if ping -c 3 -W 2 8.8.8.8 >/tmp/ping.log; then
  log "Ping to 8.8.8.8 passed"
else
  log "Ping to 8.8.8.8 blocked or unavailable"
fi

log "Cache setup script completed"
