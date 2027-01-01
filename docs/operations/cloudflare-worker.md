# Cloudflare Worker (Xray over WebSocket)

Each server's **Cloudflare agent** service can front Xray with a free
`*.workers.dev` Worker plus an origin Xray container (`amnezia-xray-cf`) on
port 8080. No custom domain is required for the basic Worker setup.

## Per-server settings

Configured on the server's **Services → Cloudflare agent** or Cloudflare API
settings endpoints:

- API token (write-only: API returns only `has_token` / `token_hint`)
- Cloudflare account ID
- Worker name/ID (or paste a `*.workers.dev` hostname; parsed into name/host)
- Worker hostname (`*.workers.dev`) and optional edge IP override
- WebSocket secret path (defaults to `/ws-<random>`)
- Origin host (Worker -> VPS, often `<ip-with-dashes>.sslip.io`) and port
  (default 8080)
- `clear_token: true` clears the stored token when updating settings

Once the per-server agent has a token, Worker name, Worker hostname and
WebSocket path, Xray user config generation automatically switches from direct
VLESS + REALITY to VLESS + WebSocket + TLS pointing at the Worker host, with
an Amnezia `vpn://` third-party Xray config and `vless://` link/QR. There is no
separate enable step; regenerate user configs after configuring/deploying the
agent. AmneziaWG is UDP and cannot be proxied through Cloudflare Workers.

## Actions/API

- Global settings API (seeded row id 1): `GET /api/cloudflare`,
  `PATCH/POST /api/cloudflare` (synchronous settings update), and
  `POST /api/cloudflare/deploy` / `POST /api/cloudflare/test` which now return
  `202 {"job": ...}` background jobs (optional body `{"server_id": N}`; deploy
  resolves the first server when omitted).
- Per-server settings/actions use the service routes:
  - `GET /api/servers/{id}/services/cloudflare` — read public config/status
  - `PATCH/POST /api/servers/{id}/services/cloudflare` — update settings
    (`ServiceConfigUpdate`)
  - `POST /api/servers/{id}/services/cloudflare/{deploy|test|start|stop|restart|install}`
    — background jobs (origin sync + Worker upload, Worker `/health` test, etc.)
- `POST /api/cloudflare/test` / service `test` requests
  `https://<worker_host>/health` and expects `worker-ok`. Global test locks
  `cloudflare:global`; deploy/test with a server hold server + service locks.

## Cloudflare API token

To deploy the Worker via API the token needs Account → **Workers Scripts →
Edit** scoped to the target account (plus account read/list access if account
ID is resolved). If deploy returns `No access to the specified resource`, the
token lacks account/Worker access; the backend now appends this scope hint to
the error and the Vue UI surfaces it in both Services → Cloudflare agent and the
server Settings → Cloudflare Worker card (with direct Deploy/Test buttons).
Update the token or deploy the generated Worker code manually in Cloudflare.

## Origin and transport notes

- `amnezia-xray-cf` runs the same Xray UUIDs as the main server and listens on
  port 8080 at the configured WebSocket path.
- Client -> Cloudflare leg is TLS; Cloudflare -> origin leg is currently plain
  WebSocket on port 8080 (use origin TLS/domain if encryption on that leg is
  required).
- The origin container is synced from current live Xray users when users are
  created/deleted or Cloudflare is deployed; if server users drift outside the
  tower, re-sync the origin from the service action/config.
- A Worker `/health` returning `worker-ok` only verifies the deployed script;
  test checks the configured WebSocket path too. If the deployed Worker has an
  older path it returns 404 `Not found` even though `/health` passes — click
  **Sync & Deploy Worker** (or trigger the service `deploy` action) after
  changing Worker settings so the deployed script matches the tower config.
- End-to-end client verification:
  `python3 ../scripts/network-tests/test_xray_config.py --job-id <config-job-id>` (run from the dashboard repo)
  runs the generated config through a Dockerized Xray client and checks HTTP/
  HTTPS requests via SOCKS, printing client logs and exit IP.

## Related

- [Protocols and containers](../reference/protocols.md)
- [HTTP API](../reference/api.md)
- [Known limitations](../knowledge/limitations.md)
