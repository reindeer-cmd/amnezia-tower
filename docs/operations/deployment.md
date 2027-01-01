# Deployment

The panel runs **locally in Docker** on the operator machine and manages remote
servers over SSH. Do not run a dashboard container on the VPN servers.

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

From the repository root:

```bash
make start             # or docker compose up -d --build
# open http://127.0.0.1:8080
```

Useful Makefile commands (`make help` lists all):

```bash
make start / up / tower   # build frontend+image and start Docker Compose
make stop / down          # stop containers (keeps data volume)
make restart              # restart containers
make reset                # stop containers and DELETE the tower data volume (fresh)
make rebuild              # rebuild and recreate
make logs                 # follow container logs
make logs-backend         # tail /data/logs/amnezia-tower.log in container
make ps / health          # compose status / health check
make shell                # shell inside container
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

To start over with a completely fresh tower (removes the named Docker volume
and all tower DB/log data):

```bash
make reset
make start
```

- Container: `amnezia-vpn-dashboard`, command `python3 -m backend.main`
  (uvicorn, single worker)
- Port binding: `127.0.0.1:8080:8080` (localhost only by default)
- Data volume: named Docker volume `vpn-dashboard-data`, mounted at `/data`
- Database: `/data/activity.db` (`DASHBOARD_DB`)
- Log files: `/data/logs/amnezia-tower.log` by default (`LOG_DIR`/`LOG_FILE`)
- `clients.json` is mounted read-only at `/app/clients.json`
- No Docker socket is mounted; server communication uses SSH from inside the
  container.
- API documentation is served by FastAPI at `/docs`, `/redoc`, and
  `/openapi.json` (behind Basic auth when `DASHBOARD_PASSWORD` is set).

### Useful commands

```bash
docker compose ps
docker compose logs -f vpn-dashboard
docker exec amnezia-vpn-dashboard tail -f /data/logs/amnezia-tower.log
docker compose up -d --build
docker compose down
curl http://127.0.0.1:8080/healthz
```

The database, SSH passwords, Cloudflare tokens, panel-user policy data, managed
client keys, and history stay in the named volume and are not in Git. Logs also
live in the volume; back up or export the DB outside the repository when needed.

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
(`make poetry-lock`) and commit `poetry.lock`. Do not commit local virtualenvs

Frontend development uses Node.js/npm (Vite builds into `../static`, git-ignored):

```bash
make frontend-install
make frontend-build
make typecheck
# or: make frontend-dev  (runs Vite on :5173 proxying /api to :8080)
```

The tests are hermetic: they use temporary SQLite databases, FastAPI
`TestClient` with `start_workers=False`, temporary log directories, and mocks
for remote operations. They do not require Docker, systemd, SSH servers, or
network access. All backend tests live in `backend/tests/`: `test_api.py`
covers API/DI/job/lock/logging behavior, while `test_activity.py`,
`test_management.py`, and `test_tower_features.py` cover activity parsing/
scraping, AWG/Xray/Cloudflare helpers, DB portability, tracker, and enforcement.

For local non-Docker development you can run the API with:

```bash
DASHBOARD_DB=/tmp/tower.db LOG_DIR=/tmp/tower-logs \
  uvicorn backend.api.app:create_app --factory --host 127.0.0.1 --port 8080
```

Run a single uvicorn worker: the background workers and job executor are
in-process.

## Configuration

All runtime settings are environment variables documented in
[configuration reference](../reference/configuration.md). Defaults are defined
in `backend/infrastructure/config.py` (`Settings`) and `docker-compose.yml`;
override them with the shell environment or a local compose/env setup (do not
commit secrets).

## Upgrade

```bash
git pull
docker compose up -d --build
```

On startup the backend applies idempotent SQLModel metadata/column migrations
(current schema version `3`, adding `job_locks`), marks stale background jobs as
failed, and clears stale locks. Database schema versions are never lowered;
importing a database older than the running panel is rejected (see
[database backup and migration](database-backup.md)).

## Security checklist

- Keep the port bound to `127.0.0.1` or put it behind an authenticated reverse
  proxy; enable `DASHBOARD_PASSWORD` if exposing beyond localhost.
- Protect the Docker volume and exported databases; they contain SSH
  credentials and client keys.
- Protect log files; they contain request metadata and operation logs but no
  passwords/tokens.
- Server-side policy files are root-only under `/opt/amnezia-tower/`.
