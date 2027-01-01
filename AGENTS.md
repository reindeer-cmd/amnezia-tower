# AGENTS.md — Amnezia Tower

Amnezia Tower is a local Docker web management panel for remote self-hosted
Amnezia servers (SSH-based). Backend is Python standard library; frontend is
plain ES modules. This repository contains the complete dashboard project and its
living documentation.

## Mandatory workflow for every agent

1. **Load the project first before editing anything.**
   - Read this file, [`README.md`](README.md), and the documentation index
     [`docs/README.md`](docs/README.md).
   - Read every category page in `docs/` relevant to the task and any nested
     `AGENTS.md` (for example [`backend/AGENTS.md`](backend/AGENTS.md),
     [`static/AGENTS.md`](static/AGENTS.md), [`tests/AGENTS.md`](tests/AGENTS.md)).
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
   - Run tests using your own Python virtual environment (standard library
     only; each developer creates their own venv; do not commit it):
     ```bash
     python -m unittest discover -s tests -v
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
├── app.py                    # HTTP server, legacy activity collector, routing
├── management.py             # compatibility facade over backend modules
├── backend/                  # Python stdlib backend modules (see backend/AGENTS.md)
├── static/                   # HTML/CSS/ES modules without build step (see static/AGENTS.md)
├── tests/                    # unittest suite (see tests/AGENTS.md)
├── docs/                     # categorized living knowledge base (see docs/AGENTS.md)
├── deploy.sh                 # local: docker compose up -d --build
├── Dockerfile / docker-compose.yml
└── clients.json / clients.example.json
```

## Commands

```bash
# tests (run from your own virtual environment)
python -m unittest discover -s tests -v

# local deployment
./deploy.sh
docker compose up -d --build
docker compose logs -f vpn-dashboard
curl http://127.0.0.1:8080/healthz
```

## Core conventions

- **Backend:** Python 3 standard library only; no pip dependencies. Raise
  `ManagementError(message, status)` for user/API/SSH errors. Keep modules
  small and feature-focused; `management.py` only re-exports backend symbols.
- **Database:** SQLite WAL, schema initialized/migrated idempotently in
  `backend/core.py`. `TOWER_SCHEMA_VERSION` must be incremented when schema
  changes; existing DB versions must never be lowered. `tower_meta` stores
  `app_id = amnezia-tower` and `schema_version`.
- **Background work:** SSH/server/service/user/config/database-import actions
  run through `backend/jobs.py` (`start_job`, `JobContext.update`) and return
  HTTP `202 {"job": ...}`. Respect target locks and return `409` when locked.
- **Frontend:** Native ES modules loaded by `static/index.html`; no bundler.
  Use `api()`, `esc()`, `showToast()`, existing state/helpers, and job/lock
  helpers (`refreshJobs`, `waitForJob`, `activeJobFor`). Escape all dynamic
  HTML.
- **Server operations:** Use existing SSH helpers in `backend/core.py` and
  preserve idempotent behavior. Never touch remote raw server users from panel
  user enforcement; the enforcer only manages users listed in
  `/opt/amnezia-tower/users.json`.
- **Upstream references:** Link Amnezia projects using public global GitHub URLs
  (`https://github.com/amnezia-vpn/...`, `https://github.com/XTLS/Xray-core`),
  never local clone folders or machine paths.

## Development environment

- The Docker image is self-contained: it installs Python and all runtime
  dependencies (`openssh-client`, `sshpass`, `qrencode`); no host Python setup is
  needed to run the panel.
- For local development/testing, each developer creates their own virtual
  environment (stdlib only) and keeps it untracked. Do not hardcode a venv name
  or commit local environment selector files / venv folders.

## Safety and repository hygiene

- Never commit secrets: SSH passwords, private keys, PSKs, Cloudflare tokens,
  real server IPs, personal usernames, runtime SQLite DBs, exports, logs,
  captures, or `.env` files. Use documentation placeholders (`203.0.113.10`,
  `example`).
- Do not store runtime state in Git; the local Docker volume
  `vpn-dashboard-data` holds `/data/activity.db`.
- Tests must not connect to real servers or write real credentials; use
  temporary directories/databases and pure functions/mocks.
- Keep `clients.json` empty in the repo; user overrides belong in local runtime
  files.

## Where to update docs

| Change | Update |
|---|---|
| Backend structure/data flow | `docs/architecture/overview.md` |
| Tables/schema/migrations/retention | `docs/architecture/database.md` |
| Jobs/locks/progress | `docs/architecture/background-jobs.md` |
| Docker/env/deploy/tests | `docs/operations/deployment.md`, `docs/reference/configuration.md` |
| Server/service/provisioning/history | `docs/operations/server-management.md`, `docs/reference/protocols.md` |
| Panel/raw users, quotas, enforcer | `docs/operations/user-management.md` |
| Export/import/version rules | `docs/operations/database-backup.md` |
| Cloudflare Worker | `docs/operations/cloudflare-worker.md` |
| HTTP routes | `docs/reference/api.md` |
| User names/`clientsTable` | `docs/reference/user-names.md` |
| Connectivity/port hopping | `docs/troubleshooting/` |
| Upstream links/compatibility/limits | `docs/knowledge/` |

## Definition of done

- Behavior implemented and tested.
- Relevant `docs/` pages updated and consistent with code.
- Tests pass in your development environment (new behavior has tests).
- No secrets/runtime artifacts staged.
- If runtime/UI changed, Docker health and relevant UI checked when feasible.
