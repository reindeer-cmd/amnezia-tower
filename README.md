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
- **Background jobs**: long-running server/service/user/config/DB-import actions
  return a job (`202`), show progress, and lock affected targets.
- **Activity + metrics**: legacy AWG activity overview and Prometheus `/metrics`.

See the feature documentation under [`docs/`](docs/README.md) for details.

## Quick start (Docker)

The Docker image is self-contained: it includes Python and all runtime
dependencies (`openssh-client`, `sshpass`, `qrencode`), so the host needs Docker
only.

```bash
./deploy.sh            # or: docker compose up -d --build
# open http://127.0.0.1:8080
```

- Container: `amnezia-vpn-dashboard`, bound to `127.0.0.1:8080`
- Data: named Docker volume mounted at `/data` (`/data/activity.db`); runtime
  data and credentials are git-ignored and stay outside the repository
- No Docker socket is mounted; all remote operations use SSH from the container

Useful commands:

```bash
docker compose ps
docker compose logs -f vpn-dashboard
docker compose up -d --build
docker compose down
curl http://127.0.0.1:8080/healthz
```

## Tests and development

The panel uses only the Python standard library. For local development/tests,
create and activate your own Python virtual environment (do not commit it or
hardcode its name in the repo), then run:

```bash
python -m unittest discover -s tests -v
```

No third-party Python packages are required.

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
app.py                    # HTTP server, legacy collector, routing
management.py             # compatibility facade over backend modules
backend/                  # stdlib backend modules
static/                   # HTML/CSS/ES modules (no build step)
tests/                    # unittest suite
docs/                     # categorized project knowledge base
Dockerfile / docker-compose.yml / deploy.sh
clients.json              # empty alias override file
```

## Security

- The local Docker volume/database contains SSH passwords, Cloudflare tokens,
  managed client keys, panel policy data, and history. Protect backups/exports
  and never commit them.
- Keep the panel bound to localhost or put it behind authentication; set
  `DASHBOARD_PASSWORD` if exposing it beyond localhost.
- Server-side policy files live root-only under `/opt/amnezia-tower/`.
