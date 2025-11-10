import os
import signal
import socket
import subprocess
import sys
import time

import httpx

try:
    import pytest
except ModuleNotFoundError:
    pytest = None  # pragma: no cover


if "GATEWAY_URL" not in os.environ:
    if pytest is not None:
        pytest.skip("host port-forward test requires GATEWAY_URL", allow_module_level=True)
    else:  # pragma: no cover - used by host tools without pytest
        print("host_port_forward_test.py: GATEWAY_URL is not set; skipping", file=sys.stderr)
        raise SystemExit(0)


GATEWAY_URL = os.environ["GATEWAY_URL"]
TOKEN = os.environ["GATEWAY_TOKEN"]
TARGET = os.environ.get("GATEWAY_TARGET", "echo.default.svc.cluster.local:8080")
CA_FILE = os.environ["GATEWAY_CA"]
LISTEN = os.environ.get("GATEWAY_LISTEN", "127.0.0.1:19080")


def wait_for_port(address: str, timeout: float = 10.0) -> None:
    host, port_str = address.split(":")
    port = int(port_str)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"{address} did not open in time")


def main() -> None:
    cmd = [
        "codex-gateway",
        "--gateway-url",
        GATEWAY_URL,
        "--token",
        TOKEN,
        "--target",
        TARGET,
        "--listen",
        LISTEN,
        "--ca-file",
        CA_FILE,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        wait_for_port(LISTEN)
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            resp = client.get(f"http://{LISTEN}")
            resp.raise_for_status()
            assert "hello" in resp.text.lower()
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
