import os

import httpx
import pytest


if "CODEX_GATEWAY_URL" not in os.environ:
    pytest.skip("workspace gateway test requires CODEX_GATEWAY_URL", allow_module_level=True)


GATEWAY_URL = os.environ["CODEX_GATEWAY_URL"]
TOKEN = os.environ["CODEX_GATEWAY_TOKEN"]


def test_gateway_health() -> None:
    with httpx.Client(base_url=GATEWAY_URL, timeout=10.0) as client:
        resp = client.get("/healthz")
        resp.raise_for_status()


def test_policy_enforcement() -> None:
    with httpx.Client(base_url=GATEWAY_URL, timeout=10.0) as client:
        resp = client.post(
            "/v1/tunnels",
            json={"token": TOKEN, "target": "blocked.internal:443"},
        )
        assert resp.status_code == 403, resp.text


def test_allowed_tunnel_lifecycle() -> None:
    with httpx.Client(base_url=GATEWAY_URL, timeout=10.0) as client:
        resp = client.post(
            "/v1/tunnels",
            json={"token": TOKEN, "target": "echo.default.svc.cluster.local:8080"},
        )
        resp.raise_for_status()
        tunnel_id = resp.json()["tunnel_id"]
        delete_resp = client.delete(f"/v1/tunnels/{tunnel_id}")
        delete_resp.raise_for_status()


if __name__ == "__main__":
    test_gateway_health()
    test_policy_enforcement()
    test_allowed_tunnel_lifecycle()
