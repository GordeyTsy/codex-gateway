# Workspace integration guide

Codex workspaces (and the bundled emulator) only allow outgoing HTTPS through a proxy. Use the `codex-gateway` CLI to keep your workflow ergonomic.

## Environment variables

Set these secrets/env vars in Codex Workspace settings:

| Variable | Description |
| --- | --- |
| `CODEX_GATEWAY_URL` | Static HTTPS URL that fronts your gateway (KeenDNS / ingress). |
| `CODEX_GATEWAY_TOKEN` | Secret generated via `codex-gateway-admin create`. |
| `CODEX_GATEWAY_TARGET` _(optional)_ | Default host:port that the CLI should forward to (useful for scripts). |
| `CODEX_GATEWAY_LISTEN` _(optional)_ | Default local addr, e.g. `127.0.0.1:15432`. |
| `CODEX_GATEWAY_CA_FILE` _(optional)_ | Path to a custom CA bundle if you self-sign the gateway certificate. |

## One-off port forward

```bash
codex-gateway tunnel \
  --gateway-url "${CODEX_GATEWAY_URL}" \
  --token "${CODEX_GATEWAY_TOKEN}" \
  --target redis.default.svc.cluster.local:6379 \
  --listen 127.0.0.1:6379 \
  --ca-file "${CODEX_GATEWAY_CA_FILE:-}"
```

The command listens locally until you press `Ctrl+C`. Every incoming local connection results in a new HTTPS tunnel, so you can have multiple clients (browser tabs, DB shells, etc.) concurrently.

## Automating with scripts

If you prefer declarative configs, create a small shell wrapper in your repo:

```bash
#!/usr/bin/env bash
set -euo pipefail

codex-gateway tunnel \
  --target "${CODEX_GATEWAY_TARGET:-demo-service.default.svc.cluster.local:8080}" \
  --listen "${CODEX_GATEWAY_LISTEN:-127.0.0.1:8080}"
```

Workspaces can now expose specific cluster services on-demand without copying secrets into the codebase.

## Troubleshooting

- `401 invalid token` – ensure the secret matches the name entry inside `gateway.yaml`. Rotate via `codex-gateway-admin`.
- `403 target not allowed` – the hostname or port is not whitelisted for this token. Update the `allow` array accordingly.
- `Failed to resolve target` – check that the Kubernetes DNS name exists from inside the namespace where the gateway pod runs.
- `Tunnel error: HTTPStatusError` – inspect the gateway logs (`kubectl logs deploy/codex-gateway -n codex-gateway`). You may have hit idle timeout or max tunnels.
