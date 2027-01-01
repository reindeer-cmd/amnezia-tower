# Amnezia Tower

Repository: <https://github.com/reindeer-cmd/amnezia-tower>

Amnezia Tower is a local Docker web management panel for remote self-hosted
Amnezia servers. It manages servers and services over SSH, supports AmneziaWG
and Xray VLESS users/configs, unified panel users with quotas/expiry, per-server
history collected by the tower, versioned SQLite export/import, and server-side
policy enforcement that works even while the tower panel is offline.

Start with the living documentation and knowledge base:
[`docs/README.md`](docs/README.md).

## Features

- **FastAPI backend**: Pydantic v2 request/action/response models, SQLModel
  (SQLAlchemy) ORM over SQLite, dependency-injector application container,
  uvicorn server, and OpenAPI docs.
- **Vue 3 frontend**: TypeScript + Vite + Pinia + Vue Router, clean layered
  structure, light/dark theme, minimal inline icons, aligned database/history
  cards, ephemeral fast service logs and guarded Cloudflare/Telegram actions.
- **Servers over SSH**: add/probe/edit/delete/provision servers, manage Docker
  services and inspect service logs/configs.
- **Server workspace**: Dashboard, Services, Users & Configs, and Settings tabs.
- **AmneziaWG + Xray**: raw user CRUD, config/QR generation for native clients
  and the Amnezia app, per-server endpoint overrides.
- **Services**: AmneziaWG, Xray core, Cloudflare Xray origin/Worker, Amnezia
  DNS, Telegram MTProxy and Telegram Web proxy (TProxy).
- **Unified panel users**: one identity across servers/protocols with
  enabled/disabled, expiry, data limit, speed policy, and AWG/Xray/Telegram
  service assignments.
- **Offline enforcement**: each server gets a small policy enforcer + 30s
  systemd timer (cron fallback) so user limits keep applying when the tower is
  offline.
- **Tower-side history**: the panel polls all configured servers over SSH and
  stores host/service/VPN metrics in `server_history`; server Dashboard shows
  latest metrics and history charts.
- **Database portability**: export a validated tower SQLite snapshot; import only
  intact Amnezia Tower databases whose schema version is not lower than the
  running panel's version.
- **Background jobs**: server/service/user/config/DB-import/Cloudflare actions
  run as persisted jobs with progress and atomic multi-entity locks.
- **Logging**: structured console + rotating file logs; log level and file path
  are environment variables (`LOG_LEVEL`, `LOG_DIR`, `LOG_FILE`).
- **Activity + metrics**: AWG activity overview and Prometheus `/metrics`.

See the feature documentation under [`docs/`](docs/README.md) for details.

## Quick start (Docker)

The Docker image is self-contained: it builds the Vue frontend, installs locked
Python dependencies with Poetry into `/opt/venv`, and installs `openssh-client`,
`sshpass`, and `qrencode`, so the host needs Docker only.

```bash
make start             # or docker compose up -d --build
# open http://127.0.0.1:8080
```

Useful Make targets:

```bash
make help              # list targets
make start             # build Vue frontend + image and start tower
make logs              # follow container logs
make health            # health check
make stop              # stop tower (keeps data volume)
make reset             # stop tower and delete its Docker data volume (fresh)
make rebuild           # force rebuild/recreate
make poetry-install    # poetry install
make poetry-lock       # refresh poetry.lock
make backend           # poetry run python -m backend.main
make backend-dev       # poetry run uvicorn --reload --factory
make frontend-build    # build Vue app into git-ignored static/
make frontend-dev      # Vite dev server with /api proxy
make test              # poetry run pytest
make typecheck         # vue-tsc
```

- Container: `amnezia-vpn-dashboard`, bound to `127.0.0.1:8080`
- Data: named Docker volume mounted at `/data` (`/data/activity.db`, logs under
  `/data/logs/`); runtime data and credentials are git-ignored and stay outside
  the repository
- No Docker socket is mounted; all remote operations use SSH from the container
- API docs: `http://127.0.0.1:8080/docs` / `/openapi.json` (behind Basic auth
  when `DASHBOARD_PASSWORD` is set)

Useful commands:

```bash
make ps
make logs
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

The tests are hermetic (temporary SQLite databases, mocked SSH/network); no
Docker or real servers are needed. Python dependency/venv management uses
Poetry with `package-mode = false` (dependencies only, no Python package).

## Documentation map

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
Makefile                  # start/stop/logs/build/frontend/backend/test commands
pyproject.toml            # Poetry dependencies/groups + pytest config (package-mode=false)
poetry.lock               # locked Python dependency graph
backend/
  api/                    # FastAPI app factory, middleware, routers, dependencies
  application/            # use cases, JobService, activity service, workers
  domain/                 # Pydantic models, errors, constants
  infrastructure/         # SQLModel ORM, SQLite, SSH/remote adapters, logging/config
  container.py            # dependency-injector application container
  main.py                 # uvicorn entrypoint
  tests/                  # pytest suite (API, jobs/locks, ORM, activity, protocols, services, DB, enforcement)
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
