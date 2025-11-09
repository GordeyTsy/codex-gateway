# Codex Gateway Architecture

## Goals

1. Provide a single HTTPS endpoint that Codex workspaces can reach even though they can only dial outbound HTTPS via a corporate MITM proxy.
2. Bridge arbitrary TCP-based protocols (databases, gRPC, Redis, etc.) through that endpoint without relying on WebSockets (blocked in Codex).
3. Scope access to specific cluster addresses via short, shareable secrets that you store as Codex workspace secrets.
4. Allow cluster administrators to opt-in additional internal services per workspace by creating new configs/keys inside the pod.

## Components

| Component | Location | Purpose |
| --- | --- | --- |
| `codex-gateway-server` | Kubernetes pod / Docker container | Terminates HTTPS, authenticates tokens, opens outbound TCP sockets, bridges bytes between the HTTPS stream and the in-cluster service. |
| `codex-gateway-admin` | Cluster shell | Adds/removes token definitions inside `/etc/codex-gateway/gateway.yaml`. Generates a high-entropy secret for each token plus a list of allowed hosts. |
| `codex-gateway` | Codex workspace / emulator | CLI that listens on `127.0.0.1:<port>` and talks to the gateway via HTTPS long-polling. The CLI is what your engineers run in scripts or terminals. |
| codex-workspace-emulator | Local Docker stack | Reproduces the HTTPS-only networking model so that tests can stand up sample services and exercise the tunnel locally. |

## Data flow

1. A workspace launches `codex-gateway tunnel --target redis.default.svc.cluster.local:6379 --listen 127.0.0.1:6379`.
2. The CLI opens a local TCP server. When a developer connects (e.g. `redis-cli -h 127.0.0.1 -p 6379`), the CLI:
   - Calls `POST /v1/tunnels` on the gateway via HTTPS with its token + target host.
   - Receives a `tunnel_id` if the token whitelist matches the host and port.
3. The CLI starts **two HTTPS requests**:
   - `POST /v1/tunnels/<id>/upload` with a chunked body that carries bytes from the local connection to the in-cluster socket.
   - `GET /v1/tunnels/<id>/download` that long-polls and streams bytes back to the workspace.
4. Inside the gateway, the server opens `asyncio.open_connection` to the allowed host and shuttles data between the `StreamReader/StreamWriter` and HTTP streams. No WebSockets are required, so the Codex proxy accepts the traffic.
5. When either side closes, the server tears down the socket and the CLI closes the local connection.

## Token policies

- Each token entry in `gateway.yaml` contains:
  - `name`
  - `secret` (shared with a workspace via secrets/env)
  - `allow` list (exact hostnames, wildcard DNS suffixes, or CIDR blocks)
  - optional overrides for idle timeouts and max concurrent tunnels
- Policies are enforced per connection:
  1. Resolve the requested hostname to a set of IPs.
  2. Check hostname suffix or IP address membership for every allow rule.
  3. Reject targets that do not match *before* opening a socket.
- Config files are hot-reloaded by reading the YAML on every access (mtime check), so rotating tokens is as simple as editing the file via `codex-gateway-admin`.

## Deployment model

```
Workspace ──HTTPS──▶ KeenDNS / Ingress ──▶ codex-gateway-server ──TCP──▶ Internal service
```

1. Run `codex-gateway-server` behind an HTTPS ingress. Provide either:
   - Direct TLS certificates to the server (mount secrets into the pod), **or**
   - Terminate TLS at your ingress controller and forward plain HTTP to the pod (set `tls` to `null` in config).
2. KeenDNS users can assign a HTTPS hostname (e.g. `https://gateway.run.mykube.keenetic.pro`) to the ingress service so that the hostname stays stable for every workspace.
3. Developers set:
   - `CODEX_GATEWAY_URL=https://gateway.run.mykube.keenetic.pro`
   - `CODEX_GATEWAY_TOKEN=<secret>`, stored as a Codex secret.
4. Optional workspace envs:
   - `CODEX_GATEWAY_TARGET` for automation pipelines.
   - `CODEX_GATEWAY_LISTEN` to reserve fixed local ports.

## Handling local-only cluster addresses

Tokens grant access to:

- FQDNs of Kubernetes services: `api.default.svc.cluster.local:8443`
- Headless services or StatefulSet pods via wildcard suffixes: `*.postgres.svc.cluster.local:5432`
- Private CIDRs (service/POD networks) if you need to hit endpoints that aren’t resolvable via DNS.

Because the allow list lives inside the pod, you can safely expose the same KeenDNS URL to every workspace: tokens partition access.

## HTTPS transport considerations

- All endpoints are JSON or binary over HTTPS. There are no WebSockets or raw TCP proxies, so the Codex proxy allows the traffic.
- Certificates:
  - Production: terminate TLS using a certificate issued for your KeenDNS or ingress hostname.
  - Development: use `scripts/generate-dev-certs.sh` to mint a throwaway CA + server cert bundle, mount it into the gateway container, and pass `--ca-file` to the CLI.
- Workspace CLI uses `httpx` which honors standard `HTTP_PROXY` variables set by Codex, so you don’t need any extra proxy configuration.

## Emulator-driven validation

- `tests/run_gateway_e2e.sh` spins up:
  - `gateway` container (built from this repo)
  - `echo-server` (HTTP) and `redis` (TCP) services bound to an isolated Docker network
  - a fake KeenDNS certificate/CA
  - codex-workspace-emulator with env vars pointing to the gateway
- The test then runs:
  - `codex-gateway tunnel` inside the emulator
  - sample clients (curl/redis-cli) to ensure HTTP-only restrictions remain enforced and that tunneled TCP succeeds.

Use the same topology to add smoke tests for your own internal services before shipping new configs.
