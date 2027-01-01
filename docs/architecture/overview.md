# Architecture overview

Amnezia Tower is a local Docker management panel for remote self-hosted Amnezia
servers. The panel runs on the operator machine (default
`http://127.0.0.1:8080`), talks to servers over SSH, and has no server-side
dashboard container.

## Components

### Backend (`backend/`)

| Module | Responsibility |
|---|---|
| `core.py` | SQLite schema/migrations, tower metadata/version, SSH (`sshpass` + `ssh`), validation, QR/`vpn://` encoding helpers |
| `awg.py` | AmneziaWG probe/install, config parsing, users, config/QR generation |
| `xray.py` | Xray probe/install, `server.json` + `clientsTable` CRUD, VLESS/REALITY configs |
| `cloudflare.py` | Per-server Cloudflare settings, Worker JS/deploy/test, Xray origin sync |
| `servers.py` | Server CRUD/detail/probe, raw user dispatch, remote monitoring helpers |
| `services.py` | Service status/actions and fresh-server provisioning (AWG, Xray, DNS, Telegram MTProxy/Web, Cloudflare origin) |
| `jobs.py` | Persisted background jobs, progress, target locks, startup recovery |
| `panel_users.py` | Unified panel users, assignments, quota worker, server-account sync, config jobs |
| `tracker.py` | Tower-side per-server SSH collection and history storage/query |
| `database.py` | Tower DB marker/version validation, consistent SQLite export, validated import |
| `enforcement.py` | Build per-server panel-user policy snapshots and install/push enforcer + systemd timer |
| `enforcer_runtime.py` | Standalone stdlib server-side enforcer installed at `/opt/amnezia-tower/user-enforcer.py` |

`management.py` is a compatibility facade re-exporting backend module symbols
for `app.py` and tests.

### HTTP server (`app.py`)

- Standard-library `ThreadingHTTPServer` on `DASHBOARD_HOST:DASHBOARD_PORT`.
- Serves `static/index.html`, ES modules under `static/js/`, and CSS.
- Exposes management APIs plus activity `/api/overview`, `/metrics`, `/healthz`.
- Background threads started at startup:
  - **Legacy activity collector** (`Collector`, default every 20s): polls the
    first server for AWG dump/`clientsTable` and stores global activity history.
  - **Server tracker** (`tracker.start_tracker_worker`, default every 60s):
    polls every server in parallel over SSH and stores per-server history.
  - **Panel-user quota worker** (`panel_users.start_quota_worker`, every 60s):
    reconciles panel-user blocked/allowed state in the tower DB.
- Optional HTTP Basic auth via `DASHBOARD_USER`/`DASHBOARD_PASSWORD`.

### Frontend (`static/`)

Plain HTML/CSS/ES modules, no build step:

| File | Area |
|---|---|
| `js/main.js` | App initialization, job-finished refresh hooks |
| `js/state.js` | Shared in-memory UI state/helpers |
| `js/api.js` | Fetch wrapper, escaping, toast, badges, downloads |
| `js/workspace.js` | Sidebar view switching, server workspace dashboard/settings, history rendering |
| `js/servers.js` | Server list/cards, add/edit server modal, provisioning selection |
| `js/services.js` | Per-service tab view, config forms, service actions/logs |
| `js/users.js` | Raw server AWG/Xray users/config modal |
| `js/panel-users.js` | Unified panel users list/modal/config/delete |
| `js/jobs.js` | Jobs polling, tray, modal, lock lookup/waiting |
| `js/database.js` | Tower DB info/export/import card |

## Data flow

1. Operator adds a server with SSH connection details in **All servers**.
2. Tower probes the server over SSH and stores status/container metadata in
   SQLite.
3. Services can be installed/repaired per server or via fresh provisioning.
4. The server tracker polls all servers and writes snapshots to
   `server_history`; the server dashboard renders latest metrics + 24h history.
5. Panel users are stored in SQLite and synced to real AWG peers/Xray UUIDs in
   background jobs. After sync the tower pushes an offline enforcement policy
   to each affected server.
6. Each server's enforcer timer applies disabled/expiry/AWG data-limit rules
   locally even if the tower is offline.
7. Long-running actions return `202 {"job": ...}`; the UI polls jobs and locks
   affected targets while they run.

## Related reading

- [Database](database.md)
- [Background jobs](background-jobs.md)
- [Deployment](../operations/deployment.md)
- [User management](../operations/user-management.md)
