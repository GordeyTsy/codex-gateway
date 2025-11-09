# Codex Gateway

Codex Gateway is an HTTPS tunnel that lets OpenAI Codex workspaces reach services that are only available inside your Kubernetes cluster (plain TCP, HTTP, gRPC, databases, etc.). Every workspace is restricted to outbound HTTPS through a MITM proxy, so we bridge arbitrary TCP protocols through a single HTTPS endpoint that you host inside your own pod or Docker container.

The repository contains:

- **Gateway server** – FastAPI service that terminates HTTPS, validates signed access tokens, and opens outbound TCP connections on behalf of a workspace.
- **Admin CLI** – creates/rotates scoped secrets that whitelist specific cluster addresses.
- **Workspace CLI** – runs inside Codex, opens a local listening port, and multiplexes traffic through the HTTPS tunnel without relying on WebSockets.
- **codex-workspace-emulator** – an automated test harness that reproduces Codex’ HTTPS-only networking model so you can validate new configs locally.

## Quick start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .

# 1) Generate a TLS certificate (self-signed for dev)
./scripts/generate-dev-certs.sh ./dev-certs

# 2) Create a token that can reach a test service
codex-gateway-admin create \
  --config ./config/gateway.yaml \
  --name demo \
  --allow "demo-service.default.svc.cluster.local:8080"

# 3) Run the HTTPS bridge
codex-gateway-server serve --config ./config/gateway.yaml

# 4) Inside Codex / emulator
codex-gateway tunnel \
  --gateway-url https://gateway.example.com \
  --token <secret from step 2> \
  --target demo-service.default.svc.cluster.local:8080 \
  --listen 127.0.0.1:8080
```

Point your KeenDNS HTTPS hostname (or any reverse proxy/Ingress) at the pod or deployment that runs `codex-gateway-server`. The gateway listens on a single static HTTPS endpoint for every workspace, while the token that you pass through Codex secrets decides which internal hostnames and ports become reachable.

## Configuration

`codex-gateway-admin` creates YAML configs under `config/gateway.yaml` with the following structure:

```yaml
listen: 0.0.0.0:8443
tls:
  cert_file: /etc/codex-gateway/tls/tls.crt
  key_file: /etc/codex-gateway/tls/tls.key
defaults:
  idle_timeout_seconds: 120
  max_tunnels_per_token: 16
tokens:
  - name: demo
    secret: sk_live_********************************
    allow:
      - demo-service.default.svc.cluster.local:8080
      - "*.svc.cluster.local:5432"
      - 10.96.0.0/12
```

- `allow` entries accept exact hostnames (`db.internal:5432`), wildcard domains (`*.svc.cluster.local`), or CIDR blocks.
- Optionally pin idle timeouts and per-token tunnel counts.
- Configs hot-reload whenever the YAML file changes, so generating a new token only requires re-running `codex-gateway-admin create`.

## Exposing the gateway (KeenDNS, ingress, or load balancer)

1. Deploy the server container inside your cluster (see `deploy/kubernetes/` for manifests).
2. Terminate HTTPS either directly in the gateway (recommended) or via an Ingress/Nginx that forwards to the pod.
3. If you already use KeenDNS to expose in-cluster HTTPS endpoints, configure a KeenDNS record that points to the ingress hostname of the gateway. Every workspace receives the same `CODEX_GATEWAY_URL` (the KeenDNS HTTPS URL).
4. For each workspace, add `CODEX_GATEWAY_TOKEN` and (optionally) `CODEX_GATEWAY_LISTEN`/`CODEX_GATEWAY_TARGET` env vars or secrets. Only hosts that were added to the token config will be reachable.

Because Codex allows outbound HTTPS only, the workspace CLI never needs elevated network permissions. It relies on the emulator-proven long-poll HTTPS tunnel (no WebSockets).

## Testing with the emulator

Read `codex-workspace-emulator/README.md` for the upstream details. To reproduce the Codex environment end-to-end:

```bash
# Build binaries, certificates, configs, and auxiliary containers
./tests/run_gateway_e2e.sh
```

The script:

1. Spawns a throwaway Docker network with:
   - the HTTPS gateway,
   - a couple of sample internal services (plain HTTP, Redis),
   - and a CA bundle that emulates your KeenDNS certificate.
2. Runs `codex-workspace-emulator` with the gate URL + secret exported.
3. Executes the workspace CLI inside the emulator to prove that:
   - HTTPS requests pass straight through while HTTP/WSS fail,
   - TCP traffic is tunneled via the gateway and reaches the sample services,
   - address scoping by tokens works (blocked hosts stay unreachable).

## Repository layout

```
codex-gateway/
├── codex_gateway/           # Python package with server and CLIs
├── codex-workspace-emulator # Official emulator for HTTPS-only Codex runtime
├── deploy/                  # Kubernetes manifests & Dockerfiles
├── scripts/                 # Helpers (certificate generation, dev automation)
├── tests/                   # Unit tests + emulator-driven scenarios
└── README.md
```

## Next steps

- Review `docs/architecture.md` for protocol details and flow diagrams.
- Read `docs/workspace.md` to wire the CLI into Codex environment variables and scripts.
- Use `deploy/kubernetes/gateway.yaml` as the baseline for your namespace.
- Integrate the CLI with your workspace bootstrap (export gateway URL + token through secrets/env vars).
