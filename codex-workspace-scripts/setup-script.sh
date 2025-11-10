#!/usr/bin/env bash
set -euo pipefail

log() {
  printf '[codex-setup] %s\n' "$*" >&2
}

REPO_URL="${CODEX_GATEWAY_REPO:-local}"
REPO_REF="${CODEX_GATEWAY_REF:-main}"
CLONE_DIR="${CODEX_GATEWAY_DIR:-/workspace/codex-gateway}"
PYTHON_BIN="${CODEX_GATEWAY_PYTHON:-python3}"
VENV_PATH="${CODEX_GATEWAY_VENV:-${CLONE_DIR}/.venv}"

if [[ "${REPO_URL}" == "local" ]]; then
  SOURCE_DIR="${WORKSPACE_ROOT:-/workspace/project}"
  rm -rf "${CLONE_DIR}"
  log "Copying local workspace from ${SOURCE_DIR} to ${CLONE_DIR}"
  rsync -a --delete --exclude '.venv/' "${SOURCE_DIR}/" "${CLONE_DIR}/"
else
  if [[ -d "${CLONE_DIR}/.git" ]]; then
    log "Repository already exists at ${CLONE_DIR}, pulling latest ${REPO_REF}"
    git -C "${CLONE_DIR}" fetch --tags --prune
    git -C "${CLONE_DIR}" checkout "${REPO_REF}"
    git -C "${CLONE_DIR}" pull --ff-only origin "${REPO_REF}"
  else
    log "Cloning ${REPO_URL} (${REPO_REF}) into ${CLONE_DIR}"
    rm -rf "${CLONE_DIR}"
    git clone --branch "${REPO_REF}" --depth=1 "${REPO_URL}" "${CLONE_DIR}"
  fi
fi

cd "${CLONE_DIR}"

log "Bootstrapping virtual environment at ${VENV_PATH}"
${PYTHON_BIN} -m venv "${VENV_PATH}"
# shellcheck disable=SC1090
source "${VENV_PATH}/bin/activate"
pip install --upgrade pip
pip install -e ".[test]"

log "Running unit tests"
pytest

log "Running HTTPS tunnel smoke checks"
if curl -fsS --max-time 10 http://ipinfo.io >/tmp/ipinfo.json; then
  log "HTTP request to ipinfo.io succeeded (unexpected in CODEx workspace, but great!)"
else
  log "WARNING: HTTP request to ipinfo.io failed as expected in HTTPS-only environment"
fi

if ping -c 3 -W 2 8.8.8.8 >/tmp/ping.log; then
  log "Ping to 8.8.8.8 passed"
else
  log "WARNING: Ping to 8.8.8.8 blocked (expected in some restricted environments)"
fi

log "Setup script completed"
