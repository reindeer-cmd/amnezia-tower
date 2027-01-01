# Amnezia Tower — VPN Dashboard

Part of [amnezia-tower](https://github.com/reindeer-cmd/amnezia-tower).

Lightweight, dependency-free Python dashboard for self-hosted Amnezia servers. It manages servers/services over SSH, supports AmneziaWG + Xray VLESS users and configs, unified panel users with quotas/expiry, per-server history collected by the tower, versioned SQLite export/import, and server-side policy enforcement that works even while the tower is offline. It also serves a live activity UI + Prometheus metrics.

## Features

- **Web server manager**: add multiple self-hosted Amnezia servers over SSH
  (host, port, user, password), probe, edit, delete, and provision fresh servers
  with selected services (AmneziaWG, Xray, DNS, Telegram MTProxy, Cloudflare origin).
- **Service workspace**: per-server tabs for Dashboard, Services, Users & Configs
  and Settings with service status/control/config forms.
- **Per-server collection**: the tower polls every configured server in parallel
  over SSH and stores host/Docker/service/VPN-user metrics history in
  `server_history`; server Dashboard shows the latest state and 24h history.
- **Unified panel users**: one user identity across servers/services with
  enabled/disabled, expiry, data limit (GB), speed policy, and per-server
  AmneziaWG / Xray VLESS / Telegram assignments. Actions sync real AWG peers and
  Xray UUIDs on the servers.
- **Offline user enforcement**: each server receives a policy snapshot and a
  small systemd timer (`amnezia-tower-enforcer.timer`, every 30s) that enforces
  disabled/expiry/AWG data limits locally even when the tower panel is offline.
  The enforcer only touches users listed in the tower policy.
- **Versioned tower database**: export a consistent SQLite snapshot with the
  `amnezia-tower` marker + schema version, and import only tower databases whose
  schema version is equal to or newer than the running panel. Lower/non-tower
  files are rejected before the live database is touched.
- **Background jobs**: long-running server/service/user/config/DB-import actions
  run as persisted background jobs with progress and target locks (HTTP 202).
- **Web user manager**: create/rename/delete AmneziaWG and Xray users, reset
  keys/UUIDs, and generate per-user native AWG/Xray configs, Amnezia `vpn://`
  keys, `vless://` links and QR codes. No desktop Amnezia app needed for management.
- Optional per-server **client endpoint override** (host/port) so generated
  configs can point to a LAN port-hopping relay, plus configurable client DNS.
- Activity dashboard: online peers, active today (24h), active in 30 days,
  configured peer count.
- Download/upload totals and current throughput rates.
- History charts: online peers and traffic throughput (1h / 6h / 24h / 7d / 30d).
- Per-user table with the **name set when creating the user in Amnezia**, online state, endpoint, last seen, per-user download/upload totals & rates and traffic sparkline.
- Recent connect/disconnect events.
- Prometheus `/metrics` endpoint with `amneziawg-exporter`-compatible names.
- Traffic-based activity fallback for AWG builds that report `latest-handshake = 0` in `awg show all dump`.
- Optional HTTP Basic auth.
- Runs on ~15–20 MB RAM (tested on a 1 GB AlmaLinux server).

## How names work

Amnezia uploads a `clientsTable` JSON file into the VPN container when users are created or renamed:

- AWG/AWG2: `/opt/amnezia/awg/clientsTable` in `amnezia-awg2` (or `amnezia-awg`)
- Xray: `/opt/amnezia/xray/clientsTable`

The dashboard reads it over SSH from the first configured server (or via
`AWG_CLIENTS_COMMAND` / Docker API when configured locally). Name priority:

1. `clients.json` override (public key prefix or allowed IP)
2. Amnezia `clientsTable` name (`clientName`)
3. fallback `Peer <ip>`

Details: [docs/USER_NAMES.md](docs/USER_NAMES.md).

Example `clients.json` (highest-priority manual overrides):

```json
{
  "clients": [
    {"name": "My laptop", "public_key": "first-8-or-more-chars-of-public-key"},
    {"name": "My phone", "allowed_ip": "10.8.1.2"}
  ]
}
```

## Configuration (environment variables)

| Variable | Default | Description |
|---|---|---|
| `AWG_CONTAINERS` | `amnezia-awg2` | Comma-separated AWG container names. |
| `AWG_DUMP_COMMAND` | _(unset)_ | Optional local command that prints `awg show all dump`. When unset, the collector polls the first configured server over SSH, then falls back to Docker API `AWG_CONTAINERS`. |
| `AWG_CLIENTS_COMMAND` | _(unset)_ | Command that prints Amnezia `clientsTable` JSON, e.g. `/usr/bin/docker exec amnezia-awg2 cat /opt/amnezia/awg/clientsTable`. |
| `AWG_CLIENTS_PATH` | derived | Override in-container path for Docker API mode (`/opt/amnezia/awg/clientsTable` for `amnezia-awg*`). |
| `AWG_CLIENTS_FILE` / `CLIENTS_FILE` | `clients.json` next to app | Manual alias overrides. |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | Docker socket used in Docker API mode. |
| `DASHBOARD_DB` | `/data/activity.db` | SQLite database path. |
| `DASHBOARD_HOST` / `DASHBOARD_PORT` | `0.0.0.0` / `8080` | HTTP bind address/port. |
| `SCRAPE_INTERVAL` | `20` | Seconds between legacy AWG activity collections. |
| `TRACKER_INTERVAL` | `60` | Seconds between per-server info/history collections. |
| `ONLINE_WINDOW` | `300` | Seconds after last handshake/traffic to consider a peer online. |
| `RETENTION_DAYS` | `30` | SQLite history retention. |
| `SERVER_NAME` | hostname | Display name and metric label. |
| `DASHBOARD_USER` / `DASHBOARD_PASSWORD` | `admin` / empty | Optional HTTP Basic auth when password is set. |

## Run locally in Docker (current deployment)

The dashboard runs as a Docker container **on this local machine** and manages
remote servers over SSH. Image: Debian bookworm slim + Python 3.11 +
`openssh-client`, `sshpass`, `qrencode`.

From this folder:

```bash
./deploy.sh
# equivalent: docker compose up -d --build
```

- container `amnezia-vpn-dashboard`, bound to `127.0.0.1:8080` on this machine
- Docker named volume `vpn-dashboard-data` mounted at `/data` (SQLite DB:
  servers + SSH credentials, managed user keys, panel users, server history,
  30-day activity history); runtime data is kept outside the repository and is git-ignored
- open <http://localhost:8080>
- No Docker socket is mounted: server monitoring and management both go over
  SSH from inside the container.

Useful commands:

```bash
cd vpn-dashboard
docker compose ps
docker compose logs -f vpn-dashboard
docker compose up -d --build     # rebuild after changes
docker compose down
```

## Web management workflow

1. Open **Servers** tab → **+ Add server**.
   - Enter SSH host, port, user and password (user needs root or passwordless sudo + Docker).
   - Optional: AWG container name (default `amnezia-awg2`), client endpoint override host/port, client DNS.
   - Check **Install AmneziaWG automatically if Docker/container is missing**
     to install Docker (supported package managers) and build/start the AWG container over SSH.
2. Click **Users & configs** on the server card. The summary shows Docker/container status, AWG port, server public key, subnet, and AWG parameters.
3. **Create user** → generates client keys, allocates next IP, appends peer to `/opt/amnezia/awg/awg0.conf`, updates `clientsTable`, syncs config, and shows:
   - native AmneziaWG `.conf` (copy/download)
   - Amnezia `vpn://...` key with QR code(s) for the Amnezia app (the app's
     600-byte chunk format, magic 1984 + QDataStream length prefix; scan each QR in order when >1)
   - endpoint, client IP, DNS and server public key
4. Existing users created in the old Amnezia app have no private key stored server-side; click **Create config** to generate new keys for that user (old device config stops working), or create a new user.
5. **Rename**, **Delete**, **Refresh**, **Install / repair AWG**, **Edit** server are available from the web UI.

SSH operations use `sshpass -e ssh` from inside the dashboard container; the configured SSH password is stored in the dashboard SQLite database. Only the dashboard server should access `/opt/amnezia-dashboard/data`.

## Management API

- `GET /api/servers`, `POST /api/servers`
- `GET|PATCH|DELETE /api/servers/{id}`
- `POST /api/servers/{id}/probe`
- `POST /api/servers/{id}/install` (`{"port": optional, "subnet": optional}`)
- `GET /api/servers/{id}/history?range=1h|6h|24h|7d|30d` — per-server metrics history
- `GET /api/servers/{id}/services`, service config/actions/provisioning routes
- `GET /api/servers/{id}/users?protocol=awg|xray`, `POST /api/servers/{id}/users`
- `POST /api/servers/{id}/users/config|reset|rename|delete` (background jobs)
- `GET|POST /api/users`, `GET|PATCH|DELETE /api/users/{id}`, `/api/users/{id}/config`
- `GET /api/jobs`, `GET /api/jobs/{id}`
- `GET /api/db` — tower database marker/schema info
- `GET /api/db/export` — download consistent tower SQLite snapshot
- `POST /api/db/import` — raw SQLite body, validated; returns background job
- `GET /api/cloudflare`, `/api/cloudflare/deploy`, `/api/cloudflare/test`

### Xray (VLESS + REALITY)

The dashboard manages both AmneziaWG and Xray on the same server.

- Server probe reads `/opt/amnezia/xray/server.json`, `clientsTable`, `xray_public.key`, `xray_short_id.key` and `xray_uuid.key` over SSH (container defaults to `amnezia-xray`, configurable per server).
- The **Users & Configs** page has a protocol switch: **AmneziaWG** / **Xray**.
- Xray users are UUID-based, so every existing user can generate a config immediately (no private key stored server-side).
- Create / rename / delete / reset UUID update `server.json` + `clientsTable` and restart `amnezia-xray` when needed.
- Generated Xray configs include:
  - **Native Xray client JSON** (VLESS + REALITY, `xtls-rprx-vision`) — copy or download `.json`; also importable as third-party config in Amnezia.
  - **`vless://` share link + QR** for native Xray clients (v2rayNG, NekoBox, Hiddify, ...).
  - **Amnezia `vpn://` key + chunked QR** for the Amnezia app (Xray container `amnezia-xray`), copy or download `.vpn`.
- Optional per-server **Xray client endpoint override host/port** (defaults to SSH host and detected Xray port, normally 443).

### Cloudflare Worker (Xray over WebSocket)

The **Servers** page has a **Cloudflare Worker (Xray)** card for using a free `*.workers.dev` Worker as a Cloudflare front for Xray — no domain required.

Settings stored in the local SQLite DB (`cloudflare_settings`):

- Enable/disable **Use Cloudflare Worker for Xray configs** — when enabled, Xray config generation switches from direct VLESS+REALITY to VLESS + WebSocket + TLS through the Worker; when disabled, direct REALITY configs are generated.
- Cloudflare API token (write-only from the API; UI shows only `has_token`/token hint)
- Account ID (optional if the token can list accounts)
- Worker name/ID (or paste the full `*.workers.dev` URL)
- Worker hostname + optional Cloudflare edge IP override
- WebSocket secret path
- Origin port (default `8080`) + origin hostname (Worker → VPS, defaults to `<ip-with-dashes>.sslip.io`)

Actions:

- **Save Cloudflare settings** — validates/stores settings (token is kept if left blank).
- **Test Worker** — calls `https://<worker_host>/health` and expects `worker-ok`.
- **Sync Origin & Deploy Worker** — writes the Xray WS origin config on the VPS (`amnezia-xray-cf` container on port 8080, same Xray user UUIDs as the main server), requires `POST` to Cloudflare Workers Scripts API to upload the generated proxy Worker code, and updates account/host metadata.

API routes:

- `GET /api/cloudflare` — public settings (no token)
- `PATCH/POST /api/cloudflare` — update settings (send `api_token` only when changing)
- `POST /api/cloudflare/deploy` — sync origin + deploy Worker via Cloudflare API
- `POST /api/cloudflare/test` — Worker `/health` test

Note: the Worker proxies WebSocket to the VPS origin over HTTP port 8080; the client→Cloudflare leg is TLS, while the Cloudflare→VPS origin leg is plain WebSocket (VLESS is not encrypted on that segment in this test setup — use a valid origin TLS cert/domain later if needed).

## API and Prometheus

- `GET /` — dashboard UI
- `GET /api/overview?range=1h|6h|24h|7d|30d` — JSON summary, series, peers, events
- `GET /metrics` — Prometheus text format:
  - `awg_current_online`, `awg_dau`, `awg_mau`, `awg_mau_abs{month}`, `awg_status`
  - `awg_configured_peers`
  - per-peer: `awg_peer_upload_bytes_total`, `awg_peer_download_bytes_total`, `awg_peer_online`, `awg_peer_last_handshake_seconds`, `awg_peer_last_active_seconds` (labels: `peer` = allowed IP, `name`, `interface`)
- `GET /healthz` — `{"ok": true}`

Example Prometheus scrape config:

```yaml
scrape_configs:
  - job_name: amnezia-vpn
    static_configs:
      - targets: ["127.0.0.1:8080"]
```

## Security notes

- Activity parsing ignores/redacts peer private keys and preshared keys; `clientsTable` only contains client names, public keys, allowed IPs and Amnezia's own byte counters.
- Keep the port bound to localhost or enable Basic auth and firewall rules.
- The local Docker deployment stores SSH passwords, Cloudflare tokens and managed client private keys in the local Docker volume (`/data/activity.db`). That data is git-ignored; protect the volume and take backups outside the repository.
- The dashboard does not have a connecting VPN client; it only monitors AWG and manages servers/users/configs over SSH. Install it only where the operator should manage those servers.
- `clientsTable` / SSH passwords are not sent to the browser; user configs/QR are only returned on explicit config/reset actions.

## Tests

This repo uses pyenv virtualenv `az-tower` (`.python-version` is set at the
repository root):

```bash
pyenv activate az-tower
python -m unittest discover -s vpn-dashboard/tests -v
```

Stdlib only; no third-party Python packages required.

## Files

```
app.py                  # HTTP server, legacy AWG collector, routing
management.py           # compatibility facade for backend modules
backend/core.py         # schema/migrations, SSH helpers, config encoding
backend/tracker.py      # tower-side per-server collection + history
backend/database.py     # tower DB marker, export/import validation
backend/enforcement.py  # policy snapshot builder + remote installer
backend/enforcer_runtime.py # standalone server-side policy enforcer
backend/services.py     # per-server services + provisioning
backend/panel_users.py  # unified panel users + sync/quota worker
backend/awg.py, xray.py, cloudflare.py, servers.py, jobs.py
static/                 # dashboard UI incl. servers, services, users, database
deploy.sh               # local: docker compose up -d --build
Dockerfile / docker-compose.yml
clients.json            # manual name overrides (empty by default)
clients.example.json
docs/USER_NAMES.md      # how Amnezia user names are stored/loaded
tests/                  # unit tests
```
