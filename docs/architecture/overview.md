# Architecture overview

Amnezia Tower is a local Docker management panel for remote self-hosted Amnezia
servers. The panel runs on the operator machine (default
`http://127.0.0.1:8080`), talks to servers over SSH, and has no server-side
dashboard container.

The backend is a **FastAPI** application built with **Pydantic v2**,
**SQLModel/SQLAlchemy** over SQLite, and a **dependency-injector** application
container. It is organized into clean layers:

```text
backend/
├── api/             # FastAPI interface layer
│   ├── app.py       # create_app() factory, lifespan, middleware, routers, static
│   ├── dependencies.py  # Depends() providers reading app.state.container
│   ├── errors.py    # consistent JSON error handlers
│   ├── middleware.py# Basic auth + request logging/security headers
│   └── routers/     # health, activity, jobs, servers, services, users, db, cloudflare
├── application/     # use cases and orchestration
│   ├── jobs.py      # JobService: typed specs, locks, injected executor
│   ├── servers.py   # server + raw-user use cases
│   ├── services.py  # service config/action use cases
│   ├── panel_users.py # unified user CRUD/sync/config/reconcile use cases
│   ├── database.py  # DB metadata/export/import use cases
│   ├── cloudflare.py# Cloudflare settings/deploy/test use cases
│   ├── activity.py  # activity overview/metrics + collector loop
│   └── workers.py   # WorkerManager (collector/tracker/quota threads)
├── domain/          # pure contracts
│   ├── models.py    # Pydantic request/action/response models
│   ├── errors.py    # AppError / ManagementError
│   └── constants.py # TOWER_APP_ID, TOWER_SCHEMA_VERSION (=3)
├── infrastructure/  # adapters
│   ├── orm.py       # SQLModel tables, engines/sessions, migrations
│   ├── config.py    # pydantic-settings Settings + LegacyConfig
│   ├── logging.py   # console + rotating file logging
│   ├── jobs.py      # JobStore persistence/locks + compatibility start_job
│   ├── core.py      # SSH helpers, validation, config encoding, service config helpers
│   ├── awg.py / xray.py / cloudflare.py / services.py / enforcement.py
│   ├── servers.py   # server CRUD/detail, raw user dispatch, remote monitor
│   ├── panel_users.py # panel user DB/job runners/quota helpers
│   ├── tracker.py   # per-server SSH collection into server_history
│   ├── database.py  # tower DB validation/export/import
│   ├── activity.py  # activity parsing, ORM queries, overview/metrics
│   └── enforcer_runtime.py # standalone server-side enforcer script
├── container.py     # AppContainer (dependency-injector)
└── main.py          # uvicorn entrypoint (single worker)
```

`AppContainer` wires the `Settings` object, `JobStore`, thread-pool executor,
`JobService`, all use cases, `ActivityService`, and `WorkerManager`. FastAPI
dependencies resolve services from `request.app.state.container`; tests can
override providers on the container.

## Runtime

- **Server:** `uvicorn` serves the `create_app()` FastAPI application on
  `DASHBOARD_HOST:DASHBOARD_PORT`. Run a single worker: background workers and
  the job executor are in-process. OpenAPI is available at `/docs`, `/redoc`, and
  `/openapi.json` (protected by Basic auth when `DASHBOARD_PASSWORD` is set).
- **Lifespan:** initializes/upgrades the SQLite schema and tower metadata
  (`backend/infrastructure/orm.py`), marks stale jobs failed and clears locks,
  then starts the background workers (unless disabled for tests). On shutdown it
  stops workers and shuts down the job executor.
- **HTTP:** FastAPI routers validate Pydantic request models, call application
  use cases, and return typed envelopes or `202 {"job": ...}`. Application
  `AppError`/`ManagementError` exceptions map to `{"error": ...}` with their
  status; Pydantic validation errors map to `400 {"error": ...}`.
- **Auth/logging middleware:** optional HTTP Basic auth (all routes except
  `/healthz`) and request logging with request IDs/security headers.
- **Logging:** stdout plus a rotating file log under `LOG_DIR` / `LOG_FILE`
  (default `/data/logs/amnezia-tower.log` in Docker); configured with
  `LOG_LEVEL`, `LOG_MAX_BYTES`, and `LOG_BACKUP_COUNT`.
- **Background workers:** `WorkerManager` runs:
  - **Legacy activity collector** (`ActivityCollector`, default every 20s):
    polls the first server for AWG dump/`clientsTable` and stores global activity
    history.
  - **Server tracker** (default every 60s): polls every server in parallel over
    SSH and stores per-server history.
  - **Panel-user quota worker** (default every 60s): reconciles panel-user
    blocked/allowed state via `PanelUserUseCases`/`JobService`.
- **Frontend:** FastAPI serves `static/index.html`, ES modules under
  `static/js/`, `static/app.js` (activity view), and CSS.

### Frontend modules

Plain HTML/CSS/ES modules, no build step:

| File | Area |
|---|---|
| `js/main.js` | App initialization, job-finished refresh hooks |
| `js/state.js` | Shared in-memory UI state/helpers |
| `js/api.js` | Fetch wrapper, escaping, toast, badges, downloads |
| `js/workspace.js` | Sidebar view switching, server workspace dashboard/settings, history rendering |
| `js/servers.js` | Server list/cards, add/edit server modal (waits for create/update jobs), provisioning |
| `js/services.js` | Per-service tab view, config forms, service actions/logs |
| `js/users.js` | Raw server AWG/Xray users/config modal |
| `js/panel-users.js` | Unified panel users list/modal/config/delete |
| `js/jobs.js` | Jobs polling, tray, modal, lock lookup (checks all job `locks`) |
| `js/database.js` | Tower DB info/export/import card |

## Data flow

1. Operator adds a server with SSH connection details in **All servers**.
2. `POST /api/servers` submits a `create-server` job (locked `server:new`). The
   job tests SSH, stores the server, and probes it; the API returns `202` and
   the UI waits for the job result.
3. Services can be installed/repaired per server or via fresh provisioning; all
   server/service/config mutations run as background jobs.
4. The server tracker polls all servers and writes snapshots to
   `server_history`; the server dashboard renders latest metrics + 24h history.
5. Panel users are stored in SQLite and synced to real AWG peers/Xray UUIDs in
   background jobs. Jobs lock the panel user plus affected AWG/Xray
   server/service targets. After sync the tower pushes an offline enforcement
   policy to each affected server.
6. Each server's enforcer timer applies disabled/expiry/AWG data-limit rules
   locally even if the tower is offline.
7. Long-running actions return `202 {"job": ...}` with `locks`; the UI polls
   jobs and locks affected entities while they run.

## Related reading

- [Database](database.md)
- [Background jobs](background-jobs.md)
- [Deployment](../operations/deployment.md)
- [HTTP API](../reference/api.md)
- [User management](../operations/user-management.md)
