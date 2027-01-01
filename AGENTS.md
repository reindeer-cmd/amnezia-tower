# AGENTS.md — Amnezia Tower

Amnezia Tower is a local Docker web management panel for remote self-hosted
Amnezia servers (SSH-based). Backend is FastAPI + Pydantic v2 + SQLModel
(SQLAlchemy) over SQLite, organized in clean layers with a
dependency-injector container; frontend is a Vue 3 + TypeScript + Vite + Pinia
app. This repository contains the complete dashboard project and its living
documentation.

## Mandatory workflow for every agent

1. **Load the project first before editing anything.**
   - Read this file, [`README.md`](README.md), and the documentation index
     [`docs/README.md`](docs/README.md).
   - Read every category page in `docs/` relevant to the task and any nested
     `AGENTS.md` (for example [`backend/AGENTS.md`](backend/AGENTS.md),
     [`backend/tests/AGENTS.md`](backend/tests/AGENTS.md),
     [`frontend/AGENTS.md`](frontend/AGENTS.md)).
   - Inspect the actual code and tests for the area; do not guess behavior.
2. **Treat `docs/` as the project's working knowledge base and source of truth.**
   - `docs/` is organized by standard categories:
     `architecture/`, `operations/`, `reference/`, `troubleshooting/`,
     `knowledge/`.
   - Do not keep all information in one file; put it in the right category and
     cross-link.
   - Do not rely on local workspace notes outside this repo.
3. **After every edit, update the docs too.**
   - Every code, config, schema, API, workflow, test-instruction, or limitation
     change must update the affected page(s) under `docs/` (and root `README.md`
     if user-facing) in the same task.
   - If an edit changes agent conventions or commands, update the relevant
     `AGENTS.md` file as well.
   - Docs must reflect the new behavior before considering the task complete.
4. **Verify before finishing.**
   - Run tests through Poetry (project uses Poetry dependency/venv management
     with `package-mode = false`; do not commit local virtualenvs):
     ```bash
     poetry install
     poetry run pytest
     ```
   - For backend/runtime/UI changes, rebuild and health-check Docker when
     possible:
     ```bash
     docker compose up -d --build
     curl http://127.0.0.1:8080/healthz
     ```
   - For UI changes, check the browser console and relevant views when possible.

## Repository map

```text
.
├── AGENTS.md                 # this file
├── README.md                 # project overview/quick start
├── pyproject.toml            # Poetry dependencies/groups + pytest config (no packaging)
├── poetry.lock               # locked Python dependencies
├── backend/
│   ├── api/                  # FastAPI factory, middleware, routers, DI deps
│   ├── application/          # use cases, JobService, activity worker, workers
│   ├── domain/               # Pydantic models, errors, constants
│   ├── infrastructure/       # SQLModel ORM, SQLite, SSH/remote adapters, logging
│   ├── container.py          # dependency-injector AppContainer
│   └── main.py               # uvicorn entrypoint
├── frontend/                 # Vue 3 + TypeScript + Vite + Pinia app (see frontend/AGENTS.md)
├── backend/tests/            # pytest suite for the whole backend (see backend/tests/AGENTS.md)
├── docs/                     # categorized living knowledge base (see docs/AGENTS.md)
├── Makefile                  # start/stop/logs/build/frontend/backend/test commands
├── Dockerfile / docker-compose.yml
└── clients.json / clients.example.json
```

## Commands

```bash
# Poetry environment + tests (package-mode = false: dependencies only)
poetry install
poetry run pytest

# or via Makefile
make poetry-install
make test

# local deployment (Docker Compose builds Vue frontend + FastAPI image)
make start
make logs
make health

# frontend development
make frontend-install
make frontend-build       # writes static/ (git-ignored)
make frontend-dev         # Vite dev server proxying /api to the backend

# backend local run through Poetry
make backend              # poetry run python -m backend.main
make backend-dev          # poetry run uvicorn --reload --factory
poetry run python -m backend.main
```

## Core conventions

- **Backend architecture:** keep layers separated. `backend/api` contains thin
  FastAPI routers/dependencies; `backend/application` contains use cases,
  `JobService`, workers; `backend/domain` contains Pydantic models/errors/
  constants; `backend/infrastructure` contains SQLModel ORM/SQLite, SSH and
  remote operation adapters, config and logging. Wire dependencies through
  `backend/container.py` and `Depends` helpers in `backend/api/dependencies.py`.
- **FastAPI/Pydantic:** declare typed Pydantic request/action/response models in
  `backend/domain/models.py`; validate request bodies with them and use FastAPI
  tools (routers, exception handlers, dependency injection, OpenAPI, TestClient,
  middleware, `response_model`, status codes). Do not return unvalidated raw
  request data.
- **Database/ORM:** use SQLModel/SQLAlchemy models and sessions from
  `backend/infrastructure/orm.py`. Do not add raw SQL data queries
  (`SELECT`/`INSERT`/`UPDATE`/`DELETE`) in backend modules; only connection
  PRAGMAs/DDL migrations and SQLite's backup API are allowed outside the ORM.
  Raise `AppError` for expected failures. Keep modules
  small and feature-focused.
- **Schema version:** SQLite WAL, schema created/migrated idempotently via
  `backend/infrastructure/orm.py`. `TOWER_SCHEMA_VERSION` lives in
  `backend/domain/constants.py` and must be incremented when schema changes;
  existing DB versions must never be lowered. `tower_meta` stores
  `app_id = amnezia-tower` and `schema_version` (currently `3`).
- **Background work:** SSH/server/service/user/config/database-import and
  Cloudflare deploy/test actions run through `JobService`/`JobStore`
  (`backend/application/jobs.py`, `backend/infrastructure/jobs.py`) and return
  HTTP `202 {"job": ...}`. Declare all affected entity locks; claims are atomic
  via the `job_locks` table and return `409` when any target is locked. Service
  container logs use the synchronous `GET .../logs` endpoint and are never
  stored in jobs/DB.
- **Logging:** use `logging.getLogger("amnezia.<area>")`. Logging is configured
  in `backend/infrastructure/logging.py` with console + rotating file handlers.
  `LOG_LEVEL`, `LOG_DIR`, `LOG_FILE`, `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT` come
  from `backend/infrastructure/config.py`. Never log passwords, tokens, or
  private keys.
- **Frontend:** Vue 3 + TypeScript + Vite + Pinia + Vue Router under
  `frontend/`, built into git-ignored `static/` (Docker builds it in a
  multi-stage Dockerfile). Keep layers (`domain`, `infrastructure`,
  `application/stores`, `presentation`) clean, use minimal inline `AppIcon`
  icons, support light/dark theme, and use the jobs store for jobs/locks.
- **Server operations:** Use existing SSH helpers in
  `backend/infrastructure/core.py` and preserve idempotent behavior. Never touch
  remote raw server users from panel user enforcement; the enforcer only manages
  users listed in `/opt/amnezia-tower/users.json`.
- **Upstream references:** Link Amnezia projects using public global GitHub URLs
  (`https://github.com/amnezia-vpn/...`, `https://github.com/XTLS/Xray-core`),
  never local clone folders or machine paths.

## Development environment

- The Docker image is self-contained: a Poetry builder stage installs locked
  main dependencies from `pyproject.toml`/`poetry.lock` into `/opt/venv`; the
  runtime image also installs `openssh-client`, `sshpass`, and `qrencode`. No
  host Python setup is needed to run the panel.
- For local development/testing, install Poetry and run `poetry install`
  (project is `package-mode = false` — Poetry manages dependencies/virtualenv,
  not a Python package). Poetry creates/uses a developer-local virtualenv; do
  not commit `.venv` or hardcode a venv name. Add/change dependencies only in
  `pyproject.toml`, then run `poetry lock` (`make poetry-lock`) and commit
  `poetry.lock`.
- Run a single uvicorn worker (`poetry run python -m backend.main` or
  `python3 -m backend.main` in the container); background workers and the job
  executor are in-process by design.

## Safety and repository hygiene

- Never commit secrets: SSH passwords, private keys, PSKs, Cloudflare tokens,
  real server IPs, personal usernames, runtime SQLite DBs, exports, logs,
  captures, or `.env` files. Use documentation placeholders (`203.0.113.10`,
  `example`).
- Do not store runtime state in Git; the local Docker volume
  `vpn-dashboard-data` holds `/data/activity.db` and `/data/logs/`.
- Tests must not connect to real servers or write real credentials; use
  temporary directories/databases and pure functions/mocks.
- Keep `clients.json` empty in the repo; user overrides belong in local runtime
  files.

## Where to update docs

| Change | Update |
|---|---|
| Backend structure/data flow/layers | `docs/architecture/overview.md` |
| Tables/schema/migrations/ORM/retention | `docs/architecture/database.md` |
| Jobs/locks/progress/executors | `docs/architecture/background-jobs.md` |
| Docker/env/logging/deploy/tests | `docs/operations/deployment.md`, `docs/reference/configuration.md` |
| Server/service/provisioning/history | `docs/operations/server-management.md`, `docs/reference/protocols.md` |
| Panel/raw users, quotas, enforcer | `docs/operations/user-management.md` |
| Export/import/version rules | `docs/operations/database-backup.md` |
| Cloudflare Worker | `docs/operations/cloudflare-worker.md` |
| HTTP routes/OpenAPI/errors | `docs/reference/api.md` |
| User names/`clientsTable` | `docs/reference/user-names.md` |
| Connectivity/port hopping | `docs/troubleshooting/` |
| Upstream links/compatibility/limits | `docs/knowledge/` |

## Definition of done

- Behavior implemented and tested with pytest.
- Relevant `docs/` pages updated and consistent with code.
- Tests pass in your development environment (new behavior has tests).
- No secrets/runtime artifacts staged.
- If runtime/UI changed, Docker health and relevant UI checked when feasible.
