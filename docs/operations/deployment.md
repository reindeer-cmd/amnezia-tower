# Deployment

The panel runs **locally in Docker** on the operator machine and manages remote
servers over SSH. Do not run a dashboard container on the VPN servers. For a
complete step-by-step setup/run walkthrough (both database backends, migrations,
local development, troubleshooting), see [`HOWTO.md`](../../HOWTO.md).

## Requirements

- Docker Engine with Docker Compose v2 on the panel machine.
- SSH access from the dashboard container to each VPN server. The SSH user
  needs root or passwordless sudo plus Docker access.
- Remote servers must have `python3` available for the installed offline user
  enforcer (used by the systemd timer/cron fallback).
- The Docker image is self-contained: a frontend builder stage installs
  Node.js/npm and builds the Vue 3/Vite app (`frontend/` → `/app/static`), a
  Python builder stage uses **Poetry** to install locked main dependencies from
  `pyproject.toml`/`poetry.lock` into `/opt/venv` (`package-mode = false`, no
  package build), and the runtime stage installs `openssh-client`, `sshpass`,
  `qrencode` on Debian bookworm-slim. No host Python/Node setup is needed to run
  the panel with Docker.

## Local Docker deployment

Copy the environment template and adjust secrets if needed (never commit `.env`):

```bash
cp .env.example .env
```

From the repository root:

```bash
make start             # SQLite default: docker compose up -d --build
# or
make start-postgres    # PostgreSQL: DASHBOARD_DB_BACKEND=postgres
# open http://127.0.0.1:8080
```

Compose defines both the tower and PostgreSQL services. `make start` starts the
stack with SQLite active; `make start-postgres` recreates the tower with
`DASHBOARD_DB_BACKEND=postgres`, waits for the PostgreSQL health check, and runs
Alembic migrations on startup. `make start-sqlite` switches back to SQLite
without touching the PostgreSQL volume.

Useful Makefile commands (`make help` lists all):

```bash
make start / up / tower   # build frontend+image and start Docker Compose (SQLite)
make start-sqlite         # start/recreate tower with SQLite backend
make start-postgres       # start/recreate tower with PostgreSQL backend
make dev / watch          # foreground Docker Compose watch: live reload on file changes
make dev-sqlite           # dev watch with SQLite backend
make dev-postgres         # dev watch with PostgreSQL backend
make stop / down          # stop containers (keeps data volumes)
make restart              # restart containers
make reset                # stop containers and DELETE tower + Postgres data volumes (fresh)
make nuke                 # full reset: containers + volumes + local DB/data files + image
make rebuild              # rebuild and recreate
make logs                 # follow tower container logs
make logs-backend         # tail /data/logs/amnezia-tower.log in container
make logs-postgres        # follow PostgreSQL logs
make db-shell             # psql inside the PostgreSQL container
make ps / health          # compose status / health check
make shell                # shell inside tower container
make migrate              # poetry run alembic upgrade head
make migration-new m="..."  # autogenerate a new migration file
make poetry-install       # poetry install
make poetry-lock          # refresh poetry.lock
make backend              # poetry run python -m backend.main
make backend-dev          # poetry run uvicorn --reload --factory
make frontend-install     # npm install in frontend/
make frontend-build       # build Vue app into git-ignored static/
make frontend-dev         # Vite dev server (proxies /api to :8080)
make typecheck            # vue-tsc
make test                 # pytest
make compose-config       # validate/show Docker Compose config
```

`make` targets use `DOCKER_CONTEXT=default` by default so compose operates on
the local Docker Engine socket; override with `DOCKER_CONTEXT=desktop-linux make
start` if your tower runs under Docker Desktop. If `docker compose down` appears
to do nothing, check `docker context show` and make sure you are using the same
context as the running container.

To start over with a completely fresh tower (removes the SQLite tower volume,
the PostgreSQL volume, and all DB/log data):

```bash
make reset
make start              # or make start-postgres
```

For a full reset including the tower image, leftover Compose project volumes,
and local runtime files (`data/`, `logs/`, local `*.db`/`*.sqlite` files), use:

```bash
make nuke               # aliases: make reset-all / make wipe
make start              # or make start-postgres
```

`make nuke` preserves `.env` and `clients.json` (configuration vs. runtime state).

- Containers: `amnezia-vpn-dashboard` (command `python3 -m backend.main`,
  uvicorn, single worker) and `amnezia-vpn-dashboard-postgres`
  (`postgres:16-alpine`)
- Port bindings: tower `127.0.0.1:8080:8080`; PostgreSQL
  `127.0.0.1:${POSTGRES_HOST_PORT:-5433}:5432`
- Tower data volume: named Docker volume `vpn-dashboard-data`, mounted at `/data`
- PostgreSQL data volume: named Docker volume
  `vpn-dashboard_vpn-dashboard-postgres`
- SQLite database (default): `/data/activity.db` (`DASHBOARD_DB`)
- PostgreSQL connection: service `postgres`, port `5432`, credentials from
  `POSTGRES_DB`/`POSTGRES_USER`/`POSTGRES_PASSWORD` (see `.env.example`)
- Log files: `/data/logs/amnezia-tower.log` by default (`LOG_DIR`/`LOG_FILE`)
- `clients.json` is mounted read-only at `/app/clients.json`
- Host SSH keys (`${HOME}/.ssh`, overridable with `SSH_KEY_DIR`) are mounted
  read-only at `/root/.ssh` for **Local SSH key** server authentication; a host
  `SSH_AUTH_SOCK` agent socket (when set) is forwarded to
  `/run/ssh-agent.sock`
- Migration files: `alembic.ini` + `backend/migrations/versions/`; applied
  automatically at startup for the active backend (see
  [database architecture](../architecture/database.md))
- No Docker socket is mounted; server communication uses SSH from inside the
  container.
- API documentation is served by FastAPI at `/docs`, `/redoc`, and
  `/openapi.json` (behind Basic auth when `DASHBOARD_PASSWORD` is set).

### Useful commands

```bash
docker compose ps
docker compose logs -f vpn-dashboard
docker compose logs -f postgres
docker exec amnezia-vpn-dashboard tail -f /data/logs/amnezia-tower.log
docker compose exec vpn-dashboard alembic current
docker compose up -d --build
docker compose down
curl http://127.0.0.1:8080/healthz
```

The database, SSH passwords, Cloudflare tokens, panel-user policy data, managed
client keys, and history stay in the data volume(s) and are not in Git. Logs
also live in the volume; back up or export the DB outside the repository when
needed.

### Live reload / dev watch mode

`make dev` (or `make dev-postgres`, `make dev-sqlite`, `make watch`, or
`make dev DB_BACKEND=postgres`) runs `docker compose watch` in the foreground.
The `develop.watch` section in `docker-compose.yml` configures:

- `backend/**` and `alembic.ini`: `sync+restart` into `/app/backend` and
  `/app/alembic.ini`, then restart the tower container (fast; Python changes and
  migrations reload without rebuilding the image). `__pycache__`, `*.pyc`, and
  `backend/tests` are ignored.
- `frontend/**`: `rebuild` (Vue assets are baked into the image; Docker rebuilds
  the frontend stage and recreates the container).
- `Dockerfile`, `pyproject.toml`, `poetry.lock`: `rebuild`.
- `clients.json` is bind-mounted read-only, so edits are visible without a
  restart. Data volumes persist across watch reloads/rebuilds.

Press `Ctrl+C` to stop watching (containers keep running; stop with `make stop`).
This requires Docker Compose v2.17+ with watch support (verified with Compose
v5.5.1 here).

## Python development and tests

The Docker image is self-contained and ready to run everything the panel needs,
so the host does not need a special Python environment to run the Docker
deployment.

Dependencies and the local Python virtual environment are managed with
**Poetry** (`package-mode = false`; Poetry manages dependencies/venv only, not a
Python package). Install Poetry, then:

```bash
poetry install           # or make poetry-install
poetry run pytest        # or make test
poetry run python -m backend.main
```

After changing dependencies in `pyproject.toml`, run `poetry lock`
(`make poetry-lock`) and commit `poetry.lock`. Do not commit local virtualenvs.

Frontend development uses Node.js/npm (Vite builds into `../static`, git-ignored):

```bash
make frontend-install
make frontend-build
make typecheck
# or: make frontend-dev  (runs Vite on :5173 proxying /api to :8080)
```

The tests are hermetic by default: they use temporary SQLite databases, FastAPI
`TestClient` with `start_workers=False`, temporary log directories, and mocks
for remote operations. They do not require Docker, systemd, SSH servers, or
network access. All backend tests live in `backend/tests/`: `test_api.py`
covers API/DI/job/lock/logging behavior, `test_database_backends.py` covers
backend selection/URL building/Alembic migrations/legacy DB adoption and has an
optional PostgreSQL integration test (enabled by `TOWER_TEST_POSTGRES_URL`, see
[HOWTO](../../HOWTO.md)), while `test_activity.py`, `test_management.py`, and
`test_tower_features.py` cover activity parsing/scraping, AWG/Xray/Cloudflare
helpers, DB portability, tracker, and enforcement.

For local non-Docker development you can run the API with SQLite:

```bash
DASHBOARD_DB=/tmp/tower.db LOG_DIR=/tmp/tower-logs \
  poetry run python -m backend.main
```

Or against the Compose PostgreSQL service:

```bash
docker compose up -d postgres
DASHBOARD_DB_BACKEND=postgres \
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5433 \
POSTGRES_DB=amnezia_tower POSTGRES_USER=amnezia POSTGRES_PASSWORD=change-me \
LOG_DIR=/tmp/tower-logs \
  poetry run python -m backend.main
```

Run a single uvicorn worker: the background workers and job executor are
in-process.

## Configuration

All runtime settings are environment variables documented in
[configuration reference](../reference/configuration.md). Defaults are defined
in `backend/infrastructure/config.py` (`Settings`) and `docker-compose.yml`;
override them with the shell environment or a local `.env` copied from
`.env.example` (do not commit secrets).

## Database migrations

Alembic migrations are versioned under `backend/migrations/versions/` and are
applied automatically on startup (new databases and upgrades). Pre-Alembic
databases are adopted and stamped once. Manual commands:

```bash
poetry run alembic current
poetry run alembic upgrade head        # or make migrate
poetry run alembic history --verbose
make migration-new m="describe change" # after editing SQLModel models
```

When changing the schema, update `orm.py` models, bump `TOWER_SCHEMA_VERSION`,
generate/review the migration, and test both SQLite and PostgreSQL. Schema
details are in [database architecture](../architecture/database.md).

## Upgrade

```bash
git pull
make start              # or make start-postgres / make rebuild
```

On startup the backend runs Alembic migrations for the active backend to head
(current schema version `6`), ensures tower metadata, marks stale background jobs
as failed, and clears stale locks. Database schema versions are never lowered;
importing a database older than the running panel is rejected (see
[database backup and migration](database-backup.md)).

## Security checklist

- Keep the port bound to `127.0.0.1` or put it behind an authenticated reverse
  proxy; enable `DASHBOARD_PASSWORD` if exposing beyond localhost.
- Protect `.env`, Docker volumes, exported databases, and PostgreSQL dumps; they
  contain SSH credentials, client keys, and tokens.
- Protect log files; they contain request metadata and operation logs but no
  passwords/tokens.
- Server-side policy files are root-only under `/opt/amnezia-tower/`.
