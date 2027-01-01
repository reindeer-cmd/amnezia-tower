# Amnezia Tower — complete setup and run guide

This guide explains how to install, configure, run, test and upgrade Amnezia
Tower locally. The panel runs on your machine in Docker and manages remote
Amnezia VPN servers over SSH.

- Web UI: `http://127.0.0.1:8080`
- API docs: `http://127.0.0.1:8080/docs`
- Health check: `http://127.0.0.1:8080/healthz`
- Supported databases: **SQLite** (default) and **PostgreSQL**, selected with
  `DASHBOARD_DB_BACKEND=sqlite|postgres`
- Schema migrations: **Alembic** (`backend/migrations/versions/`)

For deeper reference documentation, see [`docs/README.md`](docs/README.md).

## 1. Requirements

### Option A — Docker (recommended)

- Docker Engine with Docker Compose v2 (`docker compose version`)
- `make` (optional, convenient shortcuts)
- `curl` (optional, health checks)

The Docker image builds the Vue frontend, installs the locked Python
dependencies from `poetry.lock` into `/opt/venv`, and includes the SSH/QR tools
the panel needs. You do not need Python or Node.js on the host for Docker use.

> On this machine the tower runs on the Docker `default` context. The `Makefile`
> exports `DOCKER_CONTEXT=default` for you. If your Docker uses another context,
> override it, for example `DOCKER_CONTEXT=desktop-linux make start`.

### Option B — Local development

- Python 3.11+ and [Poetry](https://python-poetry.org/)
- Node.js + npm (only for building/running the Vue frontend locally)
- Docker (only if you want to run the PostgreSQL container while developing)

## 2. Get the project

```bash
git clone https://github.com/reindeer-cmd/amnezia-tower.git
cd amnezia-tower
```

Create an optional local environment file (never commit `.env`):

```bash
cp .env.example .env
```

Edit `.env` and set at least a strong PostgreSQL password if you plan to use
PostgreSQL, and optionally a panel password:

```env
DASHBOARD_PASSWORD=
POSTGRES_PASSWORD=change-me
```

## 3. Run with Docker Compose

### 3.1 Start with SQLite (default)

```bash
make start
# or: docker compose up -d --build
```

The first run builds the frontend and Python image, starts the PostgreSQL
container (available for later switching), then starts the tower container.

Verify:

```bash
make ps
make health          # {"ok":true}
curl http://127.0.0.1:8080/api/db
```

`GET /api/db` shows the active backend, schema version and connection location
(password hidden). In SQLite mode the database file is `/data/activity.db`
inside the `vpn-dashboard_vpn-dashboard-data` Docker volume.

Open `http://127.0.0.1:8080` and add your first server in **Servers**.

### 3.2 Start with PostgreSQL

```bash
make start-postgres
# or: DASHBOARD_DB_BACKEND=postgres docker compose up -d --build
```

This starts/recreates the tower container with
`DASHBOARD_DB_BACKEND=postgres`. The app waits for the PostgreSQL health check,
runs Alembic migrations (`alembic upgrade head`), then serves the UI.

- Compose service: `postgres` (`postgres:16-alpine`), container
  `amnezia-vpn-dashboard-postgres`
- Container-to-container connection: host `postgres`, port `5432`
- Host access for debugging: `127.0.0.1:5433` (configurable with
  `POSTGRES_HOST_PORT`)
- Database/user/password: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`
  (defaults `amnezia_tower`, `amnezia`, `amnezia`; change them in `.env`)
- Data volume: `vpn-dashboard_vpn-dashboard-postgres`

Open a PostgreSQL shell:

```bash
make db-shell
# inside psql: \dt, SELECT * FROM tower_meta;
```

Switch back to SQLite at any time:

```bash
make start-sqlite
# or: DASHBOARD_DB_BACKEND=sqlite docker compose up -d --build
```

Both databases can coexist: the compose stack defines both services, and the
`DASHBOARD_DB_BACKEND` flag decides which one the tower uses. The volume of the
inactive backend is left untouched.

### 3.3 First-time panel setup

1. Open `http://127.0.0.1:8080`.
2. Go to **Servers** and click **Add server**.
3. Before provisioning, optionally open **Configs** in the sidebar to review
   the built-in default service configs, add descriptions, create saved presets
   and choose one default per service type. In **Server → Services** you can
   use the global default, a saved preset, or Custom, update the global default
   from the service settings, or save custom values as a new preset.
4. Enter the SSH host, port, user and choose **SSH authentication**:
   - **Password** — enter the SSH password (stored locally in the tower database
     and never returned by the API).
   - **Local SSH key (no password)** — uses the local system keys from
     `~/.ssh` (mounted read-only into the tower container) and a forwarded SSH
     agent when available. No password is required or stored.
5. Enter the remote container names (defaults: `amnezia-awg2` for AmneziaWG,
   `amnezia-xray` for Xray) and save. The modal shows live progress, the current
   step and job log while SSH testing, saving and provisioning run in the
   background. On failure the error and log stay visible so you can fix or retry
   without losing what happened. Finished jobs keep their timestamped log
   history under **Jobs → Log**.
6. Use the server workspace tabs:
   - **Dashboard** — status, KPIs and collected history
   - **Services** — install/configure AmneziaWG, Xray, DNS, Telegram proxies,
     Cloudflare Worker
   - **Users** — raw per-server AWG/Xray users and configs/QR codes
   - **Settings** — SSH/endpoint settings and provisioning
7. Create unified panel users in **Panel users** and assign them to
   servers/services. Quotas/expiry are enforced by the tower and the server-side
   policy timer.

The panel binds to `127.0.0.1` by default. Set `DASHBOARD_PASSWORD` (and
optionally `DASHBOARD_USER`) in `.env` to enable HTTP Basic auth.

### Local SSH key authentication

Servers that already accept a key (and have no SSH password) can use **Local
SSH key** auth instead of a password:

- **Docker (default):** `docker-compose.yml` bind-mounts your host
  `${HOME}/.ssh` directory read-only at `/root/.ssh` inside the tower
  container. To use a different key directory, set `SSH_KEY_DIR` in `.env` or
  your environment before starting, e.g. `SSH_KEY_DIR=/home/you/tower-keys`.
  If `SSH_AUTH_SOCK` is set on the host, the agent socket is forwarded to the
  container as well, so passphrase-protected keys loaded in `ssh-agent`
  (`ssh-add ~/.ssh/id_ed25519`) work without prompting.
- **Local development:** `poetry run python -m backend.main` uses the current
  user's `~/.ssh` and `SSH_AUTH_SOCK` directly.
- The server must have the matching public key in
  `~/.ssh/authorized_keys` (usually `root`). The panel runs SSH non-interactively;
  it cannot prompt for a key passphrase — use an unencrypted key or add the key
  to your running SSH agent. Default OpenSSH key names (`id_ed25519`, `id_rsa`,
  `id_ecdsa`, ...) are tried automatically; the host `~/.ssh/config` is ignored
  inside the container to avoid read-only host ownership permission errors.
- In **Add server** or **Edit server**, pick **Local SSH key (no password)**.
  Switching an existing server to key auth clears its stored password; switching
  back to password auth requires entering a new password.
- If authentication fails, verify the key works from a host shell
  (`ssh -i ~/.ssh/id_ed25519 root@203.0.113.10`) and that the key directory is
  mounted (`docker exec amnezia-vpn-dashboard ls -la /root/.ssh`).

### 3.4 Live reload (dev watch mode)

If you edit project files while the panel is running, the container does not
update automatically. Run the Docker Compose watch target in the foreground:

```bash
make dev                # SQLite backend by default
make dev-postgres       # PostgreSQL backend
# or: make dev DB_BACKEND=postgres
```

`make dev` runs `docker compose watch` using the `develop.watch` rules in
`docker-compose.yml`:

- **Backend changes** (`backend/**`, `alembic.ini`) are synced into the running
  container at `/app/backend` and `/app/alembic.ini`, then the tower container
  restarts automatically (fast; no image rebuild, migrations run on restart).
- **Frontend changes** (`frontend/**`) trigger an image rebuild and container
  recreation because the Vue app is compiled into `/app/static`.
- **Dependency/build changes** (`pyproject.toml`, `poetry.lock`, `Dockerfile`)
  trigger an image rebuild and recreate.

Press `Ctrl+C` to stop watching; containers keep running (use `make stop` to
stop them). `make dev` works on an already running stack and will reconcile the
selected backend from `DB_BACKEND`.

### 3.5 Day-to-day Docker commands

```bash
make ps                 # container status
make health             # tower health check
make logs               # follow tower logs
make logs-backend       # tail /data/logs/amnezia-tower.log
make logs-postgres      # follow PostgreSQL logs
make dev / dev-postgres # watch files and reload/rebuild the tower container
make restart            # restart containers
make stop               # stop containers, keep data volumes
make rebuild            # rebuild image and recreate containers
make compose-config     # print resolved compose config
```

To start completely fresh (deletes **both** tower and PostgreSQL data volumes,
the SQLite database, Postgres data and logs):

```bash
make reset
make start              # or make start-postgres
```

For a full reset that also removes the tower image, leftover project volumes,
and local runtime files (`data/`, `logs/`, local `*.db`/`*.sqlite` files):

```bash
make nuke               # aliases: make reset-all / make wipe
make start              # or make start-postgres
```

`make nuke` keeps `.env` and `clients.json` (configuration, not runtime state).

> Warning: `make reset` and `make nuke` are destructive. Export the tower
> database first if you need a backup.

## 4. Database selection, migrations and moving data

### 4.1 Selecting the backend

| Variable | Values | Default | Purpose |
|---|---|---|---|
| `DASHBOARD_DB_BACKEND` | `sqlite` or `postgres` | `sqlite` | Active database backend |
| `DASHBOARD_DB` | path | `/data/activity.db` | SQLite file path |
| `DASHBOARD_DATABASE_URL` | SQLAlchemy URL | empty | Full URL override; takes precedence |
| `POSTGRES_HOST` | hostname | `postgres` | Postgres host |
| `POSTGRES_PORT` | port | `5432` | Postgres port |
| `POSTGRES_DB` | name | `amnezia_tower` | Postgres database |
| `POSTGRES_USER` | user | `amnezia` | Postgres user |
| `POSTGRES_PASSWORD` | password | `amnezia` | Postgres password |
| `POSTGRES_HOST_PORT` | host port | `5433` | Published Postgres port on `127.0.0.1` |

Examples:

```bash
# SQLite file path
DASHBOARD_DB_BACKEND=sqlite DASHBOARD_DB=/data/activity.db

# PostgreSQL using component variables
DASHBOARD_DB_BACKEND=postgres POSTGRES_HOST=postgres POSTGRES_PORT=5432 \
  POSTGRES_DB=amnezia_tower POSTGRES_USER=amnezia POSTGRES_PASSWORD=change-me

# Explicit URL override
DASHBOARD_DATABASE_URL='postgresql+psycopg://amnezia:change-me@postgres:5432/amnezia_tower'
```

The PostgreSQL driver is `psycopg` v3 (`postgresql+psycopg://...`).

### 4.2 Alembic migrations

Schema migrations are real Alembic files under `backend/migrations/versions/`:

- `alembic.ini` — Alembic configuration (URL is resolved at runtime from the
  same environment variables as the app)
- `backend/migrations/env.py` — SQLite/PostgreSQL-aware environment
- `backend/migrations/versions/363a02a2d3c0_initial_schema.py` — initial schema
  (all tower tables, indexes, unique constraints, `job_locks`)
- Later migrations add SSH auth mode, job logs, BigInt counters and global
  service config presets (`c4d5e6f7a8b9_config_presets.py`, schema v7)
- `backend/infrastructure/migrations.py` — startup runner used by the app

On startup the app automatically applies pending migrations to the active
backend. Existing databases created by older pre-Alembic towers (they have
`tower_meta` but no `alembic_version`) are adopted once: missing tables/columns
are added idempotently and the database is stamped at the current head.

Manual Alembic commands (run from the repository root with the same environment
variables as the app):

```bash
# apply all pending migrations
poetry run alembic upgrade head      # or: make migrate

# show current revision / history
poetry run alembic current
poetry run alembic history --verbose

# generate a new migration after changing SQLModel models
make migration-new m="add example table"
# review the generated file in backend/migrations/versions/, then commit it
```

Inside Docker:

```bash
docker compose exec vpn-dashboard alembic current
docker compose exec vpn-dashboard alembic upgrade head
```

When changing the schema, also update the SQLModel models in
`backend/infrastructure/orm.py`, bump `TOWER_SCHEMA_VERSION` in
`backend/domain/constants.py`, generate/review the Alembic migration, and test
against both SQLite and PostgreSQL.

### 4.3 Export/import and switching backends

The tower's **Database** card on the **Servers** page (or `/api/db`) can export
and import data. Exports are always portable SQLite snapshots:

- Export from SQLite uses the SQLite online backup API.
- Export from PostgreSQL copies all ORM rows into a fresh migrated SQLite
  snapshot.
- Import validates the uploaded snapshot and applies it to the **active**
  backend (replacing a SQLite file or replacing rows in PostgreSQL and resetting
  its sequences).
- Import rejects non-tower files and schema versions older than the running
  panel; it requires no other active background jobs and runs as a background
  job.

Move existing data from SQLite to PostgreSQL:

1. With SQLite active, open **Servers → Tower database → Export DB**.
2. Run `make start-postgres` (fresh empty Postgres DB is migrated on startup).
3. Open **Servers → Tower database → Import DB** and upload the exported `.db`.
4. The UI reloads with the imported data (including credentials/configs).

Move PostgreSQL → SQLite the same way: export in Postgres mode, switch with
`make start-sqlite`, then import.

PostgreSQL sequence values are resynchronized after import so new rows continue
with fresh IDs.

## 5. Local development (without the tower container)

### 5.1 Python backend with Poetry

```bash
poetry install
poetry run pytest
```

Run the backend locally with SQLite:

```bash
DASHBOARD_DB=/tmp/amnezia-tower/activity.db \
LOG_DIR=/tmp/amnezia-tower/logs \
poetry run python -m backend.main
```

Run the backend locally against the Compose PostgreSQL service:

```bash
docker compose up -d postgres
DASHBOARD_DB_BACKEND=postgres \
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5433 \
POSTGRES_DB=amnezia_tower POSTGRES_USER=amnezia POSTGRES_PASSWORD=change-me \
LOG_DIR=/tmp/amnezia-tower/logs \
poetry run python -m backend.main
```

Useful Make targets:

```bash
make poetry-install     # poetry install
make poetry-lock        # refresh poetry.lock after pyproject.toml changes
make backend            # poetry run python -m backend.main
make backend-dev        # uvicorn reload
make migrate            # alembic upgrade head
make test               # poetry run pytest
```

### 5.2 Vue frontend locally

```bash
make frontend-install
make frontend-build     # writes git-ignored static/ (served by FastAPI)
make frontend-dev       # Vite dev server on :5173, proxies /api to :8080
make typecheck
```

The Docker image builds the frontend automatically, so local Node.js is only
needed for frontend development.

### 5.3 Tests (SQLite + PostgreSQL)

Default test suite uses temporary SQLite databases and mocked SSH/network; no
Docker or real servers are required:

```bash
make test
# or: poetry run pytest
```

PostgreSQL integration test is skipped unless you point it at a throwaway test
database:

```bash
docker compose up -d postgres
docker compose exec postgres sh -c 'createdb -U "$POSTGRES_USER" amnezia_tower_test' || true

TOWER_TEST_POSTGRES_URL='postgresql+psycopg://amnezia:change-me@127.0.0.1:5433/amnezia_tower_test' \
  poetry run pytest backend/tests/test_database_backends.py -q
```

That test drops and recreates tower tables in the URL you provide — only use a
disposable database.

## 6. Configuration reference

Full variable table: [`docs/reference/configuration.md`](docs/reference/configuration.md).
Common variables:

| Variable | Default | Meaning |
|---|---|---|
| `DASHBOARD_HOST` | `0.0.0.0` | Bind address inside container |
| `DASHBOARD_PORT` | `8080` | Host/container port |
| `DASHBOARD_DB_BACKEND` | `sqlite` | `sqlite` or `postgres` |
| `DASHBOARD_DB` | `/data/activity.db` | SQLite file path |
| `DASHBOARD_DATABASE_URL` | empty | Full DB URL override |
| `DASHBOARD_USER` / `DASHBOARD_PASSWORD` | `admin` / empty | HTTP Basic auth |
| `LOG_LEVEL` | `INFO` | Console + file log level |
| `LOG_DIR` / `LOG_FILE` | `/data/logs` / derived | Rotating log location |
| `JOB_WORKERS` | `4` | Background job thread pool |
| `POSTGRES_*` | see above | PostgreSQL connection settings |

`.env` is read by both Docker Compose and the app (when run from the repo root)
and is git-ignored. Never commit `.env`, exported databases, or logs.

## 7. Data, volumes and backups

| Data | Location |
|---|---|
| SQLite DB + logs | Docker volume `vpn-dashboard_vpn-dashboard-data` → `/data` |
| PostgreSQL data | Docker volume `vpn-dashboard_vpn-dashboard-postgres` → `/var/lib/postgresql/data` |
| Manual peer aliases | `./clients.json` (mounted read-only at `/app/clients.json`, keep empty for defaults) |
| Legacy/static runtime dir | not used inside Docker; local runs use the configured `DASHBOARD_DB`/`LOG_DIR` |

Backups:

- Preferred: **Export DB** in the UI (portable SQLite snapshot, validated).
- SQLite raw copy while stopped: back up the `vpn-dashboard_vpn-dashboard-data`
  volume.
- PostgreSQL dump:

  ```bash
  docker compose exec postgres sh -c \
    'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' \
    > amnezia-tower-postgres.sql
  ```

Exports/dumps contain SSH passwords, client keys and service tokens — store
them securely outside Git.

## 8. Upgrades and rebuilds

```bash
git pull
make start              # rebuilds image + frontend; applies migrations
```

or explicitly:

```bash
make rebuild
docker compose exec vpn-dashboard alembic current
```

Migrations run automatically during startup for both SQLite and PostgreSQL.

## 9. Troubleshooting

### Port already in use

- Tower port `8080`: change `DASHBOARD_PORT` in `.env` (or stop the conflicting
  process).
- Postgres host port `5433`: change `POSTGRES_HOST_PORT` in `.env`.
- Check listeners: `ss -ltnp | grep -E ':8080|:5433'`.

### PostgreSQL is not ready / authentication failed

- `make ps` should show `amnezia-vpn-dashboard-postgres` as healthy.
- Check `make logs-postgres`.
- Confirm `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` are the same for
  the `postgres` service and the tower (they come from the same `.env` values).
- If you changed `POSTGRES_PASSWORD` after the volume was initialized, Postgres
  keeps the old password. Either use the original password or remove the
  Postgres volume (`make reset` deletes everything; or remove only the Postgres
  volume if you know that data is disposable).
- If the Postgres port is taken, set `POSTGRES_HOST_PORT` to another free port.

### `docker compose` talks to the wrong Docker context

The tower runs under the local Docker `default` context here. The Makefile
forces it; raw `docker compose` uses your active context (`docker context show`).
Use `make ...` commands or prefix raw commands:

```bash
DOCKER_CONTEXT=default docker compose ps
```

### SSH key authentication fails

- Choose **Local SSH key** in the server modal; no password is needed.
- In Docker, confirm the host key directory is mounted read-only:
  `docker exec amnezia-vpn-dashboard ls -la /root/.ssh`. Override the host path
  with `SSH_KEY_DIR=/path/to/keys` in `.env` if your keys are elsewhere.
- Passphrase-protected keys need a running agent:
  `eval "$(ssh-agent -s)" && ssh-add ~/.ssh/id_ed25519` before `make start`.
- Verify the server accepts the key from the host:
  `ssh -i ~/.ssh/id_ed25519 root@203.0.113.10`.

### Fresh-server provisioning fails on apt lock or missing Docker

On a newly created VPS, cloud-init or unattended-upgrades can hold
`/var/lib/dpkg/lock-frontend` while provisioning starts, and Docker may not be
installed yet. Provisioning now runs a server preparation step before any
service: it waits for cloud-init/apt locks (with lock-timeout retries), runs
`apt-get update`, installs base dependencies (`ca-certificates`, `curl`,
`gnupg`, `iproute2`, `iptables`, `procps`, `python3`), installs/starts Docker,
verifies the daemon, and enables IP forwarding. If preparation still fails,
the job reports `bootstrap: failed` with the package-manager error instead of
partially installing services. Fix the reported package-manager issue on the
server (or wait for its background apt process) and re-run provisioning from
**Server → Settings**.

### AmneziaWG logs show "Missing WireGuard (Amnezia VPN) kernel module"

That is expected when the host does not have the AmneziaWG kernel module: the
`amnezia-awg2` container falls back to the bundled Go userspace implementation
(`amneziawg-go`) and AWG works normally. The tower keeps AWG config/key
permissions private (`0700` directory, `0600` files), so the world-accessible
warning is not expected after a reinstall or config write.

### Xray install fails while downloading the release

- Open **Jobs → Log** for the failed Xray install job; the Docker build output
  is shown there.
- The image build passes the selected archive via `--build-arg XZIP=...` from
  the Xray service config. Confirm `release` is a valid upstream tag such as
  `v26.10.31` and that the server can reach
  `https://github.com/XTLS/Xray-core/releases/download/<release>/Xray-linux-64.zip`.
- **Services → Xray core** supports RAW/XHTTP/mKCP transport, REALITY/TLS/None
  security, flow, SNI/site, fingerprint, ALPN, XHTTP and mKCP tuning. Save
  settings, then use **Apply config / restart** (or **Reinstall**) to write a
  validated `server.json` and recreate the container.

### Empty UI / old code after edits

Code is baked into the image (not bind-mounted). Rebuild after changing backend
or frontend files:

```bash
make start              # rebuilds if needed
# or force:
make rebuild
```

### Database import fails

- Only valid Amnezia Tower snapshots with schema version ≥ the running panel are
  accepted.
- Wait for other background jobs to finish; import is exclusive.
- On PostgreSQL, import replaces tower rows and resets sequences; verify with
  `make db-shell` if needed.

### Logs

```bash
docker compose logs -f vpn-dashboard
make logs-backend       # /data/logs/amnezia-tower.log
```

Set `LOG_LEVEL=DEBUG` in `.env` and restart for verbose logs.

## 10. Security checklist

- Keep `127.0.0.1` port bindings (default) or put the panel behind an
  authenticated TLS reverse proxy.
- Enable `DASHBOARD_PASSWORD` if the UI is reachable beyond localhost.
- Protect `.env`, Docker volumes, database exports and PostgreSQL dumps; they
  contain SSH credentials, private keys, tokens and user policies.
- Do not commit runtime data (`.env`, `*.db`, logs, exports) to Git.
