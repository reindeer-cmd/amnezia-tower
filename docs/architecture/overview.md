# Architecture overview

Amnezia Tower is a local Docker management panel for remote self-hosted Amnezia
servers. The panel runs on the operator machine (default
`http://127.0.0.1:8080`), talks to servers over SSH, and has no server-side
dashboard container.

The backend is a **FastAPI** application built with **Pydantic v2**,
**SQLModel/SQLAlchemy** over **SQLite or PostgreSQL** (selected with
`DASHBOARD_DB_BACKEND`), **Alembic** schema migrations, and a
**dependency-injector** application container. It is organized into clean
layers:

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
│   ├── errors.py    # AppError
│   └── constants.py # TOWER_APP_ID, TOWER_SCHEMA_VERSION (=7)
├── migrations/      # Alembic env.py, template, versioned migration files
├── infrastructure/  # adapters
│   ├── orm.py       # SQLModel tables, SQLite/PostgreSQL engines/sessions
│   ├── migrations.py# Alembic runner + legacy DB adoption
│   ├── config.py    # pydantic-settings Settings (DB backend select)
│   ├── logging.py   # console + rotating file logging
│   ├── jobs.py      # JobStore persistence/locks + compatibility start_job
│   ├── core.py      # SSH helpers, validation, config encoding, service config helpers
│   ├── bootstrap.py # fresh-server apt lock wait, base deps and Docker install
│   ├── config_presets.py # global service config presets + server mode resolution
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
- **Lifespan:** applies Alembic migrations for the active SQLite/PostgreSQL
  backend and ensures tower metadata (`backend/infrastructure/orm.py`,
  `migrations.py`), marks stale jobs failed and clears locks, then starts the
  background workers (unless disabled for tests). On shutdown it stops workers
  and shuts down the job executor.
- **HTTP:** FastAPI routers validate Pydantic request models, call application
  use cases, and return typed envelopes or `202 {"job": ...}`. Application
  `AppError` exceptions map to `{"error": ...}` with their
  status; Pydantic validation errors map to `400 {"error": ...}`.
- **Auth/logging middleware:** optional HTTP Basic auth (all routes except
  `/healthz`) and request logging with request IDs/security headers.
- **Logging:** stdout plus a rotating file log under `LOG_DIR` / `LOG_FILE`
  (default `/data/logs/amnezia-tower.log` in Docker); configured with
  `LOG_LEVEL`, `LOG_MAX_BYTES`, and `LOG_BACKUP_COUNT`.
- **Background workers:** `WorkerManager` runs:
  - **Activity collector** (`ActivityCollector`, default every 20s):
    polls the first server for AWG dump/`clientsTable` and stores global activity
    history.
  - **Server tracker** (default every 60s): polls every server in parallel over
    SSH and stores per-server history.
  - **Panel-user quota worker** (default every 60s): reconciles panel-user
    blocked/allowed state via `PanelUserUseCases`/`JobService`.
- **Service config presets:** global `config_presets` (one default per service
  type) are managed from the **Configs** page or updated from a server service's
  settings. Each server service resolves its effective config from `default`,
  a saved `preset`, or `custom`, preserving server-local secrets/keys.
- **Frontend:** FastAPI serves the Vite-built Vue application from `static/`
  (`index.html`, hashed JS/CSS assets) with SPA history fallback for non-API
  paths.

### Frontend (`frontend/`)

Vue 3 + TypeScript + Vite + Pinia + Vue Router, built into the git-ignored
`static/` directory. The Docker image builds it in a multi-stage frontend stage
(`npm ci && npm run build`) and copies the output into `/app/static`.

| Path | Responsibility |
|---|---|
| `src/domain/` | Typed API/domain models, formatting helpers, constants (framework-free) |
| `src/infrastructure/api.ts` | Typed fetch client, job/endpoint helpers, downloads/copy |
| `src/application/stores/` | Pinia stores/use cases: `activity`, `jobs`, `servers`, `database`, `panelUsers`, `workspace`, `ui` (theme/toasts/config modal) |
| `src/presentation/views/` | `ActivityView`, `ServersView`, `PanelUsersView`, `ServerWorkspaceView` |
| `src/presentation/components/` | App shell pieces, `ServerModal`, `ConfigModal`, `JobsTray`, `LineChart`, `Sparkline`, `ServerDashboard`, `ServerServices`, `ServerUsers`, `ServerSettings`, `BaseModal`, `ToastHost`, `AppIcon` |
| `src/styles/` | Base styles + light/dark theme variables (`[data-theme]`) |
| `src/router.ts` / `src/main.ts` | History routes and app bootstrap |

UI behavior:

- Light/dark theme toggle persisted in `localStorage`; minimal inline SVG icons
  via `AppIcon`; responsive sidebar/workspace layouts. The light theme uses
  darker accessible accent/status colors and explicit hover/active states so
  selected navigation, buttons, badges and charts keep readable contrast
  (including on hover).
- Add/edit server form supports password or **Local SSH key (no password)**
  authentication; key mode uses the container's mounted `~/.ssh`/agent and does
  not store a password.
- Overview (`/activity`) only polls and renders activity data when at least one
  server exists. With no servers configured it shows an add-server empty state
  (and stops/resets activity polling) instead of the overview/collector error.
- Overview has tabs: **Activity** (existing activity KPIs/charts/users/events)
  and **Server health & usage**, fed by per-server tracker history
  (`GET /api/servers/{id}/history`): per-server reachability,
  host/OS/uptime/latency, CPU load/memory/disk meters, AWG/Xray user counts,
  VPN traffic totals, host network RX/TX, Docker container count and service
  health chips, plus fleet summary pills (reachable servers, online AWG users,
  Xray clients, running services, VPN traffic).
- Generating a panel-user config from the **Configs** picker closes the picker
  once the config is ready, opens the config/QR modal with all generated files,
  and shows a “Config and files ready” notice.
- Tower database card uses aligned stat/action columns on the Servers page;
  server dashboard KPIs (4-column grid), history metrics and charts align in
  consistent grids.
- Background jobs tray/modal polls `/api/jobs`; `activeJobFor` checks every lock
  in a job's `locks` array. Jobs have persistent per-job logs
  (`GET /api/jobs/{id}/logs`) shown in an expandable timeline in the jobs modal.
  Job waits are used for server/service/user/config/DB/Cloudflare actions.
- The Add/Edit server modal shows the live job phase, percentage, current
  message and log lines while creating/updating/provisioning; inputs/close are
  locked during the operation and failures keep the error/log visible for retry
  or close.
- Service logs use the synchronous `GET .../logs` endpoint: they load quickly,
  auto-refresh while the log panel is open, are cleared on service switch/unmount
  and are never persisted in jobs or the database.
- Service forms auto-save pending Cloudflare/Telegram MT/Telegram Web settings
  before install/deploy/test actions; Telegram Web validates hostname + ACME
  email and surfaces port conflicts (e.g. Xray on 443) inline.

## Data flow

1. Operator adds a server with SSH connection details in **All servers**.
2. `POST /api/servers` submits a `create-server` job (locked `server:new`). The
   job tests SSH, stores the server, and probes it; the API returns `202` and
   the UI waits for the job result.
3. Services can be installed/repaired per server or via fresh provisioning; all
   server/service/config mutations run as background jobs.
4. The server tracker polls all servers and writes snapshots to
   `server_history`; the server dashboard renders latest metrics + 24h history.
5. Panel users are stored in the configured database (SQLite or PostgreSQL)
   and synced to real AWG peers/Xray UUIDs in background jobs. Jobs lock the
   panel user plus affected AWG/Xray server/service targets. After sync the
   tower pushes an offline enforcement policy to each affected server.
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
