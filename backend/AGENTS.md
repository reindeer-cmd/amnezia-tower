# Backend agent instructions

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), [`docs/AGENTS.md`](../docs/AGENTS.md),
   and the relevant architecture/operations/reference/knowledge pages linked
   from the docs index (including
   [`docs/knowledge/limitations.md`](../docs/knowledge/limitations.md)).
2. Inspect `backend/` and `backend/tests/` for the module being changed.

## Layers and module rules

- **`backend/api/`** — FastAPI interface layer.
  - `app.py`: `create_app()` factory, lifespan (DB init, job recovery, worker
    start/stop), middleware registration, router includes, static mount.
  - `dependencies.py`: `Request`/`Depends` helpers returning services from the
    DI container (`app.state.container`).
  - `errors.py`: consistent `{"error": ...}` handlers (`AppError` -> its status,
    Pydantic validation -> 400, unexpected -> 500 without leaking internals).
  - `middleware.py`: Basic auth (all routes except `/healthz` when
    `DASHBOARD_PASSWORD` is set) and request logging/request IDs/security
    headers.
  - `routers/`: thin typed routes. Keep request/response schemas in
    `backend/domain/models.py` and delegate to application use cases.
- **`backend/application/`** — use cases and orchestration.
  - `jobs.py`: `JobService` (typed `JobSpec`, lock checks, injected executor,
    progress/status, logging).
  - `servers.py`, `services.py`, `panel_users.py`, `database.py`,
    `cloudflare.py`: use cases that build lock sets and job runners around
    infrastructure operation adapters.
  - `activity.py`: activity overview/metrics service + collector loop.
  - `workers.py`: `WorkerManager` for collector/tracker/quota daemon threads.
- **`backend/domain/`** — pure contracts.
  - `models.py`: Pydantic v2 request/action/response models.
  - `errors.py`: `AppError` with HTTP status.
  - `constants.py`: `TOWER_APP_ID`, `TOWER_SCHEMA_VERSION`.
- **`backend/infrastructure/`** — adapters.
  - `orm.py`: SQLModel table models, SQLite/PostgreSQL engine/session helpers,
    tower metadata initialization and PostgreSQL sequence reset. **All data
    access uses SQLModel/SQLAlchemy sessions; do not write raw SQL data
    queries.** Only connection PRAGMAs, Alembic DDL migrations, the SQLite
    backup API and PostgreSQL sequence maintenance may use driver calls.
  - `migrations.py` + `../migrations/versions/`: Alembic runner (startup + CLI)
    and versioned migration files. Schema changes require a reviewed Alembic
    migration and bumping `TOWER_SCHEMA_VERSION`; legacy pre-Alembic DBs are
    adopted/stamped once.
  - `config.py`: pydantic-settings `Settings` (all env vars, including
    `DASHBOARD_DB_BACKEND=sqlite|postgres`, `DASHBOARD_DB`,
    `DASHBOARD_DATABASE_URL`, `POSTGRES_*`).
  - `logging.py`: console + rotating file logging (`LOG_LEVEL`, `LOG_DIR`,
    `LOG_FILE`, `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`).
  - `jobs.py`: SQLModel-backed `JobStore`/locks (`job_locks` PK enforces
    exclusivity), progress, persisted `job_logs` history (`JobContext.update`
    and `.log`), recovery, import-job fallback; low-level compatibility
    `start_job()` used by adapters.
  - `activity.py`: activity DB helpers (ORM), AWG dump parsing, Docker API
    fallback, overview/Prometheus metrics.
  - `core.py`: SSH helpers (`_run_ssh` with password/sshpass or local
    SSH-key/agent auth, `_header`, `_sh_quote`), validation,
    QR/`vpn://` encoding, service config helpers (ORM). Do not lower
    `TOWER_SCHEMA_VERSION`; add Alembic migrations under
    `backend/migrations/versions/` for schema changes.
  - `awg.py`, `xray.py`: protocol probes/install/raw user CRUD/config generation.
  - `servers.py`: server CRUD/detail, raw user dispatch, remote monitor.
  - `services.py`: per-server service status/actions, fast `service_logs()` (no DB persistence),
    Telegram Web port-conflict validation and provisioning.
  - `cloudflare.py`: per-server/global Cloudflare settings, Worker JS/deploy/test,
    Xray WS origin sync.
  - `panel_users.py`: unified panel users, assignments, sync/config job runners,
    quota reconciliation, job runner factories.
  - `tracker.py`: tower-side per-server SSH collection into `server_history` and
    history query.
  - `database.py`: tower DB metadata/validation, portable SQLite snapshot export
    (SQLite backup or PostgreSQL row copy), validated import into SQLite or
    PostgreSQL (reject non-tower and lower schema versions).
  - `enforcement.py`: build policy snapshot + install/push enforcer via SSH.
  - `enforcer_runtime.py`: standalone stdlib script copied to servers; must stay
    stdlib-only and runnable as a script (`python3 user-enforcer.py`). Only
    modifies users present in `/opt/amnezia-tower/users.json`; never touches
    unrelated raw server users.
- **`backend/container.py`** — dependency-injector `AppContainer` wiring
  settings, job store/executor/service, use cases, activity service, workers.
  Add new services here and inject them via `api/dependencies.py`.
- **`backend/main.py`** — uvicorn entrypoint (single worker).

## After every edit

- Update affected docs in the same change:
  - schema/migrations/export version/ORM -> `docs/architecture/database.md`,
    `docs/operations/database-backup.md`
  - jobs/locks/executor -> `docs/architecture/background-jobs.md`,
    `docs/reference/api.md`
  - endpoints/Pydantic errors/OpenAPI -> `docs/reference/api.md`
  - env/config/logging -> `docs/reference/configuration.md`,
    `docs/operations/deployment.md`
  - server/service/provision/tracker -> `docs/operations/server-management.md`
  - panel users/enforcer -> `docs/operations/user-management.md`,
    `docs/knowledge/limitations.md`
  - Cloudflare -> `docs/operations/cloudflare-worker.md`
  - protocol/config details -> `docs/reference/protocols.md`,
    `docs/reference/user-names.md`
  - new limits -> `docs/knowledge/limitations.md`
- Do not leave docs stale; `docs/` is the working source of truth.

## Testing and safety

- Install dependencies with Poetry (`poetry install`; project uses
  `package-mode = false`) and run `poetry run pytest` (or `make test`).
- All backend tests live in `backend/tests/`: `test_api.py` (FastAPI/DI/jobs/
  locks/logging), `test_database_backends.py` (backend selection, Alembic
  migrations, legacy adoption, optional PostgreSQL integration via
  `TOWER_TEST_POSTGRES_URL`), `test_activity.py`
  (parsing/scraping/overview/metrics), `test_management.py`
  (AWG/Xray/Cloudflare helpers), and `test_tower_features.py` (DB
  portability/tracker/enforcement).
- Add pytest tests for new backend behavior using temporary SQLite DBs,
  FastAPI `TestClient`, mocks, and pure functions; never use real servers,
  passwords, tokens, private keys, or real IPs in tests. Schema changes must be
  reflected in a new Alembic migration under `backend/migrations/versions/`.
- Raise `AppError` for expected failures with appropriate HTTP status; avoid
  leaking secrets in errors/API responses (`_server_public` strips passwords,
  Cloudflare public view strips tokens).
- Do not log SSH passwords, tokens, or policy secrets.
