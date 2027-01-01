# Configuration

## Environment variables

Defaults are defined by the pydantic-settings `Settings` model in
`backend/infrastructure/config.py`; `docker-compose.yml` passes the common ones.
Set secrets through environment/compose overrides, never commit them. A local
`.env` file is read by `pydantic-settings` when present (git-ignored).

| Variable | Default | Description |
|---|---|---|
| `DASHBOARD_HOST` | `0.0.0.0` | HTTP bind address inside container |
| `DASHBOARD_PORT` | `8080` | HTTP port |
| `DASHBOARD_DB_BACKEND` | `sqlite` | Database backend: `sqlite` or `postgres` |
| `DASHBOARD_DB` | `/data/activity.db` | SQLite database path (or full SQLAlchemy URL) |
| `DASHBOARD_DATABASE_URL` | unset | Optional full SQLAlchemy URL; overrides backend switch/component settings when set |
| `POSTGRES_HOST` | `postgres` | PostgreSQL host |
| `POSTGRES_PORT` | `5432` | PostgreSQL port |
| `POSTGRES_DB` | `amnezia_tower` | PostgreSQL database name |
| `POSTGRES_USER` | `amnezia` | PostgreSQL user |
| `POSTGRES_PASSWORD` | `amnezia` | PostgreSQL password (set via `.env`/env; never commit real values) |
| `POSTGRES_HOST_PORT` | `5433` | Host port published by Compose for PostgreSQL on `127.0.0.1` (compose interpolation only) |
| `SSH_KEY_DIR` | `${HOME}/.ssh` | Host key directory mounted read-only at `/root/.ssh` in the tower container for **Local SSH key** auth (Compose interpolation only) |
| `SSH_AUTH_SOCK` | unset | Host ssh-agent socket forwarded to `/run/ssh-agent.sock` by Compose (optional; passphrase-protected keys) |
| `AWG_CONTAINERS` | `amnezia-awg2` | Comma-separated AWG container names for local/Docker monitoring fallback |
| `AWG_DUMP_COMMAND` | unset | Optional local shell command printing `awg show all dump` |
| `AWG_CLIENTS_COMMAND` | unset | Optional command printing Amnezia `clientsTable` JSON |
| `AWG_CLIENTS_PATH` | derived | Override in-container `clientsTable` path for local Docker mode |
| `CLIENTS_FILE` | `/app/clients.json` in container | Manual alias overrides JSON |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | Local Docker API socket for non-SSH monitoring fallback |
| `SCRAPE_INTERVAL` | `20` | Seconds between AWG activity scrapes (min 5) |
| `TRACKER_INTERVAL` | `60` | Seconds between per-server tracker collections (min 15) |
| `QUOTA_INTERVAL` | `60` | Seconds between panel-user quota reconciliations (min 5) |
| `ONLINE_WINDOW` | `300` | Seconds after last handshake/traffic to count a peer online |
| `RETENTION_DAYS` | `30` | Retention for activity history and `server_history` |
| `SERVER_NAME` | hostname | Display name / metric label |
| `DASHBOARD_USER` | `admin` | HTTP Basic auth username |
| `DASHBOARD_PASSWORD` | empty | Enable HTTP Basic auth when non-empty |
| `LOG_LEVEL` | `INFO` | Console + file logging level (`DEBUG`, `INFO`, ...) |
| `LOG_DIR` | `/data/logs` | Directory used when `LOG_FILE` is not set |
| `LOG_FILE` | unset | Explicit log file path (overrides `LOG_DIR`); resolved default is `<LOG_DIR>/amnezia-tower.log` |
| `LOG_MAX_BYTES` | `10485760` | Rotating log file max size before rotation (min 1024) |
| `LOG_BACKUP_COUNT` | `5` | Number of rotated log files to keep |
| `JOB_WORKERS` | `4` | Background job thread-pool workers (min 1) |

Logging always writes to stdout and to the rotating file path unless the file
path cannot be created (in which case a warning is logged and console logging
continues). In Docker the log file lives in the named volume at
`/data/logs/amnezia-tower.log` by default.

### Database selection examples

```bash
# SQLite (default)
DASHBOARD_DB_BACKEND=sqlite DASHBOARD_DB=/data/activity.db

# PostgreSQL via component variables
DASHBOARD_DB_BACKEND=postgres \
  POSTGRES_HOST=postgres POSTGRES_PORT=5432 \
  POSTGRES_DB=amnezia_tower POSTGRES_USER=amnezia POSTGRES_PASSWORD=change-me

# Explicit URL override (masks password in logs/API)
DASHBOARD_DATABASE_URL='postgresql+psycopg://amnezia:change-me@postgres:5432/amnezia_tower'
```

`DASHBOARD_DB_BACKEND` accepts `sqlite`/`sqlite3` or
`postgres`/`postgresql`/`psql`/`pg` (aliases are normalized). Invalid values
fail configuration validation at startup. Compose sets `POSTGRES_PORT=5432` for
the tower container so the host publishing port is controlled separately with
`POSTGRES_HOST_PORT`. See [`HOWTO.md`](../../HOWTO.md) for complete setup/run
steps and backend switching.

### `clients.json`

Optional manual peer aliases (highest priority over server `clientsTable`):

```json
{
  "clients": [
    {"name": "Laptop", "public_key": "first-8-or-more-characters"},
    {"name": "Phone", "allowed_ip": "10.8.1.2"}
  ]
}
```

## Server fields

Per-server settings are stored in the configured database (SQLite or
PostgreSQL) and edited via the server modal:

- SSH host/port/user
- SSH authentication mode: `password` (default; password stored locally) or
  `key` (local system `~/.ssh` keys + optional forwarded ssh-agent, no stored
  password)
- AWG container (default `amnezia-awg2`)
- Xray container (default `amnezia-xray`)
- Client endpoint override host/port (AWG and Xray separately) — used in
  generated configs/QRs (relay/NAT scenarios)
- Client DNS (default `1.1.1.1, 8.8.8.8`)
- Detected port/public key/subnet/tracker status (read/probe results)

Service-specific settings (Xray modes, Cloudflare, Telegram, DNS) live in
`server_services.config_json` and are edited in the Services tab. Xray config
keys include `release`, `port`, `transport`, `security`, `flow`, `sni`,
`fingerprint`, `alpn`, `xhttp_*`, and `mkcp_*` — see
[protocols](protocols.md) for valid values and defaults.

## Server-side enforcer files

Installed on each managed server when policies are pushed/provisioned:

| Path | Purpose |
|---|---|
| `/opt/amnezia-tower/user-enforcer.py` | Standalone stdlib policy enforcer |
| `/opt/amnezia-tower/users.json` | Policy snapshot (`0600`) |
| `/opt/amnezia-tower/enforcer-state.json` | Local enforcement state (`0600`) |
| `/opt/amnezia-tower/enforcer.lock` | Prevent overlapping runs |
| `/etc/systemd/system/amnezia-tower-enforcer.service` | Oneshot service |
| `/etc/systemd/system/amnezia-tower-enforcer.timer` | 30s timer (cron fallback `/etc/cron.d/amnezia-tower-enforcer` when systemd is unavailable) |

## Ports and containers (defaults)

| Component | Container | Default port/protocol |
|---|---|---|
| AmneziaWG | `amnezia-awg2` (configurable) | UDP `37699` (server-config dependent) |
| Xray VLESS/REALITY | `amnezia-xray` (configurable) | TCP/UDP `443` |
| Cloudflare Xray origin | `amnezia-xray-cf` | TCP `8080` HTTP WebSocket |
| Amnezia DNS | `amnezia-dns` | internal `172.29.172.254` / Docker network |
| Telegram MTProxy | `amnezia-mtproxy` | TCP `8443` standard (443 is used by Xray) |
| Telegram Web proxy | `amnezia-tproxy` | TCP `80`/`443` when hostname + ACME configured |

See [protocols](protocols.md) and [API](api.md).
