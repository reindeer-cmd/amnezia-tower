# Amnezia Tower

Repository: <https://github.com/reindeer-cmd/amnezia-tower>

Amnezia Tower is a local Docker web management panel for remote self-hosted
Amnezia servers. It manages servers and services over SSH, supports AmneziaWG
and Xray VLESS users/configs, unified panel users with quotas/expiry, per-server
history collected by the tower, versioned SQLite export/import, and server-side
policy enforcement that works even while the tower panel is offline.

New here? Follow the complete step-by-step [setup and run guide](HOWTO.md).
Start with the living documentation and knowledge base:
[`docs/README.md`](docs/README.md).

## Features

- **FastAPI backend**: Pydantic v2 request/action/response models, SQLModel
  (SQLAlchemy) ORM over SQLite or PostgreSQL (selected with
  `DASHBOARD_DB_BACKEND`), Alembic schema migrations, dependency-injector
  application container, uvicorn server, and OpenAPI docs.
- **Vue 3 frontend**: TypeScript + Vite + Pinia + Vue Router, clean layered
  structure, accessible high-contrast light/dark themes, minimal inline icons,
  aligned database/history cards, ephemeral fast service logs and guarded
  Cloudflare/Telegram actions.
- **Servers over SSH**: add/probe/edit/delete/provision servers with password or
  local SSH-key authentication (host `~/.ssh` mounted read-only and optional
  ssh-agent forwarding, no stored password for key servers), manage Docker
  services and inspect service logs/configs.
- **Server workspace**: Dashboard, Services, Users & Configs, and Settings tabs.
- **AmneziaWG + Xray**: raw user CRUD, config/QR generation for native clients
  and the Amnezia app, per-server endpoint overrides, configurable Xray
  transport/security/flow/SNI/XHTTP/mKCP modes matching the Amnezia client.
- **Services**: AmneziaWG, Xray core, Cloudflare Xray origin/Worker, Amnezia
  DNS, Telegram MTProxy and Telegram Web proxy (TProxy).
- **Global configs**: reusable service config presets with descriptions, one
  default preset per service type, and per-server Default / saved preset /
  Custom selection; services can update the global default or save custom
  values as a new preset.
- **Unified panel users**: one identity across servers/protocols with
  enabled/disabled, expiry, data limit, speed policy, and AWG/Xray/Telegram
  service assignments.
- **Offline enforcement**: each server gets a small policy enforcer + 30s
  systemd timer (cron fallback) so user limits keep applying when the tower is
  offline.
- **Tower-side history**: the panel polls all configured servers over SSH and
  stores host/service/VPN metrics in `server_history`; server Dashboard shows
  latest metrics and history charts.
- **Database portability**: export a validated portable SQLite snapshot from
  either SQLite or PostgreSQL; import only intact Amnezia Tower databases whose
  schema version is not lower than the running panel's version into the active
  backend.
- **Background jobs**: server/service/user/config/DB-import/Cloudflare actions
  run as persisted jobs with progress, persistent per-job log history and atomic
  multi-entity locks; the add/edit server modal shows live job progress/logs.
- **Logging**: structured console + rotating file logs; log level and file path
  are environment variables (`LOG_LEVEL`, `LOG_DIR`, `LOG_FILE`).
- **Activity + metrics**: AWG activity overview and Prometheus `/metrics`.

See the feature documentation under [`docs/`](docs/README.md) for details.

## Quick start (Docker)

The Docker image is self-contained: it builds the Vue frontend, installs locked
Python dependencies with Poetry into `/opt/venv`, and installs `openssh-client`,
`sshpass`, and `qrencode`, so the host needs Docker only.

```bash
make start             # SQLite mode (default): docker compose up -d --build
# or
make start-postgres    # PostgreSQL mode (DASHBOARD_DB_BACKEND=postgres)
# open http://127.0.0.1:8080
```

Both SQLite and PostgreSQL services are defined in `docker-compose.yml`; the
`DASHBOARD_DB_BACKEND` flag chooses the active backend. The panel
`http://127.0.0.1:8080` starts with an empty database; add your SSH servers in
the UI.

Useful Make targets:

```bash
make help              # list targets
make start             # build Vue frontend + image and start tower (SQLite)
make start-sqlite      # start with DASHBOARD_DB_BACKEND=sqlite
make start-postgres    # start with DASHBOARD_DB_BACKEND=postgres
make dev               # watch project files and reload/rebuild tower (Compose watch)
make dev-postgres      # same live reload with PostgreSQL backend
make logs              # follow tower container logs
make logs-postgres     # follow PostgreSQL logs
make db-shell          # psql in the PostgreSQL container
make health            # health check
make stop              # stop tower + postgres (keeps data volumes)
make reset             # stop and delete ALL data volumes (fresh DBs/logs)
make nuke              # full reset: containers + volumes + local DB/data files + image
make rebuild           # force rebuild/recreate
make migrate           # poetry run alembic upgrade head
make migration-new m="..."  # autogenerate a new Alembic migration
make poetry-install    # poetry install
make poetry-lock       # refresh poetry.lock
make backend           # poetry run python -m backend.main
make backend-dev       # poetry run uvicorn --reload --factory
make frontend-build    # build Vue app into git-ignored static/
make frontend-dev      # Vite dev server with /api proxy
make test              # poetry run pytest
make typecheck         # vue-tsc
```

- Containers: `amnezia-vpn-dashboard` (port `127.0.0.1:8080`) and
  `amnezia-vpn-dashboard-postgres` (host port `127.0.0.1:5433` by default)
- SQLite data: named Docker volume mounted at `/data` (`/data/activity.db`, logs
  under `/data/logs/`)
- PostgreSQL data: named Docker volume `vpn-dashboard_vpn-dashboard-postgres`
- Migrations: Alembic files under `backend/migrations/versions/`, applied
  automatically at startup
- Copy `.env.example` to `.env` to customize backend/password/ports (never
  commit `.env`)
- No Docker socket is mounted; all remote operations use SSH from the container
- API docs: `http://127.0.0.1:8080/docs` / `/openapi.json` (behind Basic auth
  when `DASHBOARD_PASSWORD` is set)

Useful commands:

```bash
make ps
make logs
make logs-postgres
make db-shell
make rebuild
make stop
make health
docker exec amnezia-vpn-dashboard tail -f /data/logs/amnezia-tower.log
```

## Tests and development

Python dependencies and the local virtualenv are managed with **Poetry**
(`package-mode = false` — dependency/environment management only, no package
build). Install Poetry, then:

```bash
poetry install           # or: make poetry-install
poetry run pytest        # or: make test
poetry run python -m backend.main
```

When dependencies change, update `pyproject.toml`, run `poetry lock`
(`make poetry-lock`), and commit `poetry.lock`. Do not commit local virtualenvs.

The tests are hermetic by default (temporary SQLite databases, mocked
SSH/network); no Docker or real servers are needed. An optional PostgreSQL
integration test runs when `TOWER_TEST_POSTGRES_URL` points at a throwaway
database (see [`HOWTO.md`](HOWTO.md)). Python dependency/venv management uses
Poetry with `package-mode = false` (dependencies only, no Python package).

## Documentation map

- [Complete setup and run guide (HOWTO)](HOWTO.md)
- [Documentation index / knowledge base](docs/README.md)
- [Architecture](docs/architecture/overview.md)
- [Deployment](docs/operations/deployment.md)
- [Server management](docs/operations/server-management.md)
- [User management](docs/operations/user-management.md)
- [Database backup and migration](docs/operations/database-backup.md)
- [Configuration reference](docs/reference/configuration.md)
- [HTTP API](docs/reference/api.md)
- [Protocols and containers](docs/reference/protocols.md)
- [Troubleshooting](docs/troubleshooting/connectivity.md)
- [Amnezia ecosystem links](docs/knowledge/amnezia-ecosystem.md)
- [Known limitations](docs/knowledge/limitations.md)
- [Agent/contributor instructions](AGENTS.md)

## Repository layout

```text
AGENTS.md                 # agent/contributor workflow and docs-update rules
HOWTO.md                  # complete setup/run/configuration guide
Makefile                  # start/stop/logs/build/frontend/backend/test commands
pyproject.toml            # Poetry dependencies/groups + pytest config (package-mode=false)
poetry.lock               # locked Python dependency graph
alembic.ini               # Alembic configuration
.env.example              # documented environment template
backend/
  api/                    # FastAPI app factory, middleware, routers, dependencies
  application/            # use cases, JobService, activity service, workers
  domain/                 # Pydantic models, errors, constants
  infrastructure/         # SQLModel ORM, SQLite/PostgreSQL engine, Alembic runner, SSH adapters, logging/config
  migrations/             # Alembic environment and versioned migration files
  container.py            # dependency-injector application container
  main.py                 # uvicorn entrypoint
  tests/                  # pytest suite (API, jobs/locks, ORM, backends/migrations, activity, protocols, services, DB, enforcement)
frontend/
  src/domain/             # types, formatting, constants
  src/infrastructure/     # typed API client/download helpers
  src/application/stores/ # Pinia stores/use cases
  src/presentation/       # App shell, views, components
  src/styles/             # base styles + light/dark theme
  package.json / vite.config.ts
static/                   # git-ignored build output generated from frontend/ (Docker builds it)
docs/                     # categorized project knowledge base
Dockerfile / docker-compose.yml
clients.json              # empty alias override file
```

## Security

- The local Docker volume/database contains SSH passwords, Cloudflare tokens,
  managed client keys, panel policy data, and history. Protect backups/exports
  and never commit them.
- Keep the panel bound to localhost or put it behind authentication; set
  `DASHBOARD_PASSWORD` if exposing it beyond localhost.
- Server-side policy files live root-only under `/opt/amnezia-tower/`.
- Logs may contain hostnames/request metadata but never SSH passwords or
  Cloudflare tokens; still store them securely.
