# Deployment

The panel runs **locally in Docker** on the operator machine and manages remote
servers over SSH. Do not run a dashboard container on the VPN servers.

## Requirements

- Docker Engine with Docker Compose v2 on the panel machine.
- SSH access from the dashboard container to each VPN server. The SSH user
  needs root or passwordless sudo plus Docker access.
- Remote servers must have `python3` available for the installed offline user
  enforcer (used by the systemd timer/cron fallback).
- No Python packages are installed in the image; the dashboard uses the Python
  standard library. The image installs `openssh-client`, `sshpass`, and
  `qrencode` on Debian bookworm-slim.

## Local Docker deployment

From the repository root:

```bash
./deploy.sh
# equivalent: docker compose up -d --build
# open http://127.0.0.1:8080
```

- Container: `amnezia-vpn-dashboard`
- Port binding: `127.0.0.1:8080:8080` (localhost only by default)
- Data volume: named Docker volume `vpn-dashboard-data`, mounted at `/data`
- Database: `/data/activity.db` (`DASHBOARD_DB`)
- `clients.json` is mounted read-only at `/app/clients.json`
- No Docker socket is mounted; server communication uses SSH from inside the
  container.

### Useful commands

```bash
docker compose ps
docker compose logs -f vpn-dashboard
docker compose up -d --build
docker compose down
curl http://127.0.0.1:8080/healthz
```

The database, SSH passwords, Cloudflare tokens, panel-user policy data, managed
client keys, and history stay in the named volume and are not in Git. Back up or
export the DB outside the repository when needed.

## Python development and tests

The Docker image is self-contained and ready to run everything the panel needs
(Debian Python plus `openssh-client`, `sshpass`, and `qrencode`), so the host
does not need a special Python environment to run the Docker deployment.

For local development/tests, each developer creates their own Python virtual
environment (standard library only; local environment selector files and venv
folders are git-ignored). Use whatever environment name/location you prefer and
do not hardcode it in the repository:

```bash
python3 -m venv <your-venv>
source <your-venv>/bin/activate
python -m unittest discover -s tests -v
```

## Configuration

All runtime settings are environment variables documented in
[configuration reference](../reference/configuration.md). Defaults are defined
in `app.py` and `docker-compose.yml`; override them with the shell environment
or a local compose/env setup (do not commit secrets).

## Upgrade

```bash
git pull
docker compose up -d --build
```

On startup the dashboard applies idempotent SQLite schema migrations and marks
stale background jobs as failed. Database schema versions are never lowered;
importing a database older than the running panel is rejected (see
[database backup and migration](database-backup.md)).

## Security checklist

- Keep the port bound to `127.0.0.1` or put it behind an authenticated reverse
  proxy; enable `DASHBOARD_PASSWORD` if exposing beyond localhost.
- Protect the Docker volume and exported databases; they contain SSH
  credentials and client keys.
- Server-side policy files are root-only under `/opt/amnezia-tower/`.
