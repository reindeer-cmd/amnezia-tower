# Backend agent instructions

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), [`docs/AGENTS.md`](../docs/AGENTS.md),
   and the relevant architecture/operations/reference/knowledge pages linked
   from the docs index (including
   [`docs/knowledge/limitations.md`](../docs/knowledge/limitations.md)).
2. Inspect `backend/` and `tests/` for the module being changed.

## Module rules

- `core.py` — schema/migrations/tower metadata, SSH helpers (`_run_ssh`,
  `_header`, `_sh_quote`), validation, config encoding. Do not lower
  `TOWER_SCHEMA_VERSION`; add idempotent migrations to `init_management_db()`.
- `awg.py`, `xray.py` — protocol probes/install/raw user CRUD/config generation.
- `servers.py` — server CRUD/probe/detail, raw user dispatch, remote monitor.
- `services.py` — per-server service status/actions/provisioning.
- `cloudflare.py` — per-server Cloudflare settings, Worker JS/deploy/test,
  Xray WS origin sync.
- `jobs.py` — persisted jobs/progress/locks. Long SSH/network mutations must be
  submitted via `start_job()` and lock their target (`server`, `service`,
  `user`, `config`, `database`). APIs handling them return `202 {"job": ...}`.
- `panel_users.py` — unified panel users, assignments, sync jobs, quota worker.
  After sync, push offline policies via `enforcement`.
- `tracker.py` — tower-side per-server SSH collection into `server_history` and
  history API query. No remote persistent collector.
- `database.py` — tower DB metadata/validation, SQLite backup export, validated
  import (reject non-tower and lower schema versions).
- `enforcement.py` — build policy snapshot + install/push enforcer via SSH.
- `enforcer_runtime.py` — standalone script copied to servers; must stay
  stdlib-only and runnable as a script (`python3 user-enforcer.py`). Only modify
  users present in `/opt/amnezia-tower/users.json`; never touch unrelated raw
  server users.
- `management.py` — compatibility facade only; re-export modules/symbols.

## After every edit

- Update affected docs in the same change:
  - schema/migrations/export version -> `docs/architecture/database.md`,
    `docs/operations/database-backup.md`
  - jobs/locks -> `docs/architecture/background-jobs.md`, `docs/reference/api.md`
  - endpoints -> `docs/reference/api.md`
  - env/config -> `docs/reference/configuration.md`
  - server/service/provision/tracker -> `docs/operations/server-management.md`,
    `docs/operations/deployment.md`
  - panel users/enforcer -> `docs/operations/user-management.md`,
    `docs/knowledge/limitations.md`
  - Cloudflare -> `docs/operations/cloudflare-worker.md`
  - protocol/config details -> `docs/reference/protocols.md`,
    `docs/reference/user-names.md`
  - new limits -> `docs/knowledge/limitations.md`
- Do not leave docs stale; `docs/` is the working source of truth.

## Testing and safety

- Use your own local Python virtual environment (stdlib only):
  `python -m unittest discover -s tests -v`.
- Add unit tests for new backend behavior using temp SQLite DBs and mocks/pure
  functions; never use real servers, passwords, tokens, private keys, or real
  IPs in tests.
- Raise `ManagementError` for expected failures with appropriate HTTP status;
  avoid leaking secrets in errors/API responses (`_server_public` strips
  passwords, Cloudflare public view strips tokens).
- Do not log SSH passwords or policy secrets.
