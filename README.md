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

### Workspace bootstrap scripts

Inside an actual Codex workspace, you usually do not control how the repository is checked out. Drop the provided helper scripts into `codex-workspace-scripts/` (already tracked in this repo) and Codex will automatically execute them during workspace provisioning:

| Script | Purpose |
| ------ | ------- |
| `codex-workspace-scripts/setup-script.sh` | Clones the repo, bootstraps a virtualenv, installs `codex-gateway`, runs `pytest`, and performs HTTPS-only smoke checks (curl to `http://ipinfo.io` and `ping 8.8.8.8`). |
| `codex-workspace-scripts/setup-from-cache-script.sh` | Reuses the cached environment, re-runs the test suite, and repeats the network diagnostics. |

To validate locally:

```bash
HOST_REPO=$(pwd) HOST_REPO_NAME=$(basename "$(pwd)") \
  docker compose -f codex-workspace-emulator/docker-compose.yml run --rm \
  -e CODEX_SKIP_SUBMODULES=1 workspace run-setup
```

This mirrors the Codex setup pipeline without pushing code.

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

## Automated host installation (scripts/setup.sh)

The repository ships with a one-shot installer that can deploy `codex-gateway` either via Docker Compose or to a Kubernetes cluster (e.g., your kubeadm-based environment on `gt-dell-730`). The installer consumes `scripts/.env.codex-workspace`, so start by copying the template:

```bash
cp scripts/.env.codex-workspace.example scripts/.env.codex-workspace
$EDITOR scripts/.env.codex-workspace
```

Key variables:

| Variable | Description |
| -------- | ----------- |
| `INSTALL_MODE` | `compose` or `kubernetes`. |
| `GATEWAY_IMAGE` | Docker image to deploy (set `BUILD_GATEWAY_IMAGE=true` to build automatically). |
| `GATEWAY_CONFIG` | Path to the gateway YAML policy file. |
| `TLS_CERT` / `TLS_KEY` | Paths where the installer will place the generated certificate and key. |
| `TLS_DOMAINS` | Comma-separated SAN list for the certificate (add your KeenDNS hostname such as `codex-gateway-https-proxy.cyberspace.keenetic.link`). |
| `SSH_IMAGE_REGISTRY` | Optional registry prefix (e.g. `registry:443/`). When set, the installer tags/pushes the image to that registry and deploys using the prefixed reference. |
| `COMPOSE_TLS_PORT` | Host port that exposes the HTTPS listener when using Docker Compose. |
| `KUBE_NAMESPACE`, `KUBE_NODE_NAME`, `KUBE_HTTPS_NODEPORT` | Kubernetes namespace, target node (e.g., `gt-dell-730`), and NodePort values. |
| `KEENDNS_*` | Informational values printed after install so you can point the KeenDNS entry (`codex-gateway-https-proxy.cyberspace.keenetic.link`) to the correct backend/port. |

Then run:

```bash
scripts/setup.sh
```

The script will:

1. Check for required tools (`docker compose` or `kubectl`).
2. Generate TLS certificates (CA + SAN entries from `TLS_DOMAINS`) if the target files do not exist.
3. Build the gateway image (optional) and bring up either the Compose stack or the Kubernetes Deployment + NodePort Service bound to `gt-dell-730`.
4. Print KeenDNS/domain hints, the CA bundle path, and a checklist for configuring Codex workspace secrets/env vars.

Re-running the installer detects an existing deployment and offers to tear it down before reinstalling.

### Codex workspace checklist

Use the installer output as the source of truth, but every workspace should receive:

| Item | Value |
| ---- | ----- |
| Secret | `CODEX_GATEWAY_TOKEN` (generated via `codex-gateway-admin create ...`). |
| Env | `CODEX_GATEWAY_URL` – public HTTPS endpoint printed by `setup.sh`. |
| Env | `CODEX_GATEWAY_TARGET` – Kubernetes service/port you plan to access. |
| Env | `CODEX_GATEWAY_LISTEN=127.0.0.1:9000` (or any free local port). |
| Env | `CODEX_GATEWAY_CA_FILE` – path to the uploaded `ca.crt` generated by the installer. |
| Files | `codex-workspace-scripts/setup-script.sh` and `setup-from-cache-script.sh` (tracked in the repo). |

Typical CLI command inside the workspace:

```bash
codex-gateway \
  --gateway-url "${CODEX_GATEWAY_URL}" \
  --token "${CODEX_GATEWAY_TOKEN}" \
  --target "${CODEX_GATEWAY_TARGET}" \
  --listen "${CODEX_GATEWAY_LISTEN:-127.0.0.1:9000}" \
  --ca-file "${CODEX_GATEWAY_CA_FILE}"
```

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
