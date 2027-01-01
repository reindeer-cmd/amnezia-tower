# Database

Tower supports two database backends selected with `DASHBOARD_DB_BACKEND`:

| Backend | Selection | Default location | Driver/URL |
|---|---|---|---|
| SQLite (default) | `DASHBOARD_DB_BACKEND=sqlite` | `DASHBOARD_DB=/data/activity.db` | `sqlite:///...` via Python stdlib |
| PostgreSQL | `DASHBOARD_DB_BACKEND=postgres` | Compose service `postgres:5432` | `psycopg` v3 (`postgresql+psycopg://...`) |

`DASHBOARD_DATABASE_URL` can also supply a full SQLAlchemy URL and overrides the
component settings. In Docker, `POSTGRES_HOST=postgres`, `POSTGRES_PORT=5432`,
and `POSTGRES_DB`/`POSTGRES_USER`/`POSTGRES_PASSWORD` configure the connection.
The application never logs passwords; database info/status masks them.

All application data access uses **SQLModel/SQLAlchemy** ORM models and sessions
defined in `backend/infrastructure/orm.py`; backend modules do not execute raw
SQL data queries. SQLite connections enable WAL mode and a busy timeout via a
connection hook; PostgreSQL engines use `pool_pre_ping` with a small pool so
worker threads can share them safely.

## Schema migrations (Alembic)

Schema creation and upgrades are owned by **Alembic**:

- `alembic.ini` — Alembic configuration (project root)
- `backend/migrations/env.py` — SQLite/PostgreSQL-aware environment. The URL is
  resolved from the app `Settings` for CLI usage, or an engine is passed by the
  in-app runner.
- `backend/migrations/versions/363a02a2d3c0_initial_schema.py` — initial schema
  (all tower tables, indexes, unique constraints)
- `backend/migrations/versions/8f3c1b2d4e5a_add_server_ssh_auth.py` — adds
  `servers.ssh_auth` (`password` default or `key`) for local SSH-key auth
- `backend/migrations/versions/a1b2c3d4e5f6_add_job_logs.py` — adds the
  `job_logs` table for persistent background-job history
- `backend/migrations/versions/b3c4d5e6f7a8_bigint_usage_counters.py` — converts
  resource/traffic byte counters and user data limits to PostgreSQL `BIGINT`
  (64-bit) to prevent overflow on real servers
- `backend/migrations/versions/c4d5e6f7a8b9_config_presets.py` — adds global
  `config_presets` and per-server `server_services.config_mode`/`preset_id`
- `backend/infrastructure/migrations.py` — startup runner used by the app

On startup `orm.initialize_database()` calls `migrations.run_migrations()` to
apply `upgrade head` to the active backend before ensuring tower metadata and
starting workers.

- **Legacy adoption:** databases from pre-Alembic Tower releases have
  `tower_meta` but no `alembic_version`. They are adopted once: missing tables
  are created from SQLModel metadata and legacy column additions are applied
  idempotently, then the database is stamped at head. A database with a foreign
  `tower_meta.app_id` is rejected before stamping.
- **Manual commands:** `poetry run alembic upgrade head` /
  `make migrate`, `alembic current`, `alembic history`,
  `make migration-new m="description"` (autogenerate). Run them with the same
  `DASHBOARD_DB_BACKEND`/connection env as the app. Inside the container:
  `docker compose exec vpn-dashboard alembic current`.
- **New schema changes:** edit the SQLModel models in `orm.py`, bump
  `TOWER_SCHEMA_VERSION`, generate/review an Alembic migration under
  `backend/migrations/versions/`, and test against SQLite and PostgreSQL.
- PostgreSQL serial sequences are resynchronized after explicit-id imports via
  `orm.reset_sequences()` (`pg_get_serial_sequence`/`setval`, maintenance only).

## Tower metadata and versioning

`tower_meta` is a key/value marker table:

| Key | Value |
|---|---|
| `app_id` | `amnezia-tower` |
| `schema_version` | current integer schema version (`7` at time of writing) |

- `initialize_database()` sets `app_id = amnezia-tower` and ensures
  `schema_version` is at least the running panel's `TOWER_SCHEMA_VERSION`
  (`backend/domain/constants.py`).
- Existing schema versions are never lowered: a database with a higher version
  keeps its version value.
- A database with a different `app_id` is rejected.
- `alembic_version` tracks applied Alembic revisions independently of the
  compatibility marker `tower_meta.schema_version`.
- Current schema version 7 adds global service config presets
  (`config_presets`) and per-server service config mode/preset reference
  (`server_services.config_mode`, `preset_id`), following version 6's `BIGINT`
  usage counters, version 5's `job_logs`, version 4's `servers.ssh_auth` and
  version 3's `job_locks`.

## ORM models

SQLModel table classes in `orm.py` mirror the tables below:
`TowerMeta`, `Server`, `ManagedClient`, `ConfigPreset`, `ServerService`, `Job`,
`JobLock`, `PanelUser`, `PanelUserService`, `CloudflareSetting`,
`ServerHistory`, `Peer`, `Sample`, `Snapshot`, `Event`.

- Engines are cached per normalized key (absolute SQLite path or database URL)
  and sessions are created with `Session` from SQLModel
  (`session_scope(db_key)`); SQLite uses `check_same_thread=False` and a 15s
  timeout so worker threads can share an engine safely.
- Use ORM queries (`select`, `session.get`, `session.add`, `session.delete`) and
  SQLAlchemy expression filters/aggregations. Do not add raw SQL data queries.
- Only connection PRAGMAs, Alembic DDL migrations, SQLite's backup API used by
  DB export/import, and PostgreSQL sequence maintenance operate below the ORM.

## Tables

### Server management

- `servers` — SSH connection fields (`ssh_auth` = `password` or `key`; password
  stored locally only, cleared for key auth), AWG/Xray
  container names, client endpoint overrides, DNS, probe status/detected port/
  public key/subnet, tracker status (`tracker_reachable`, `last_seen`,
  `tracker_error`), timestamps.
- `managed_clients` — private keys/PSKs for AWG users created by the tower so
  configs/QRs can be regenerated.
- `config_presets` — global per-service-type config presets: `service`, unique
  `name`, `description`, `config_json`, `is_default` (one default per service,
  enforced in application logic), timestamps.
- `server_services` — per-server service enable/config JSON plus `config_mode`
  (`default`/`preset`/`custom`) and optional `preset_id`. Preset fields resolve
  from the selected global preset while local secrets/keys stay in
  `config_json`.
- `cloudflare_settings` — global Cloudflare config (legacy global seed row id
  1); stores API token internally, never returned by public API.

### Users and jobs

- `panel_users` — unified panel identity: name, note, enabled, expiry,
  data-limit bytes, speed-limit policy, timestamps.
- `panel_user_services` — assignment per `(user, server, service)` with
  credential JSON (client id/UUID, allowed IP, active/status/blocked reason),
  unique per user/server/service.
- `jobs` — persisted background job state/progress/messages/results/errors.
  Indexed by target and status.
- `job_locks` — active entity locks held by jobs: `(job_id, target_type,
  target_key)` with composite primary key `(target_type, target_key)`. Rows are
  inserted atomically with the job and deleted when it finishes, enforcing
  exclusivity even for multi-lock jobs.
- `job_logs` — append-only chronological job history (`id`, `job_id` indexed,
  `ts`, `level`, optional `progress`, `message`). Rows are created for queued,
  progress, custom detail, completion/failure and recovery events, preserved
  for the running import job across a DB swap, and pruned when their job falls
  outside the latest 200 finished jobs.

### Server history

`server_history` stores per-server samples collected by the tower tracker:

- `ts`, `server_id`, `reachable`, `latency_ms`
- hostname, OS, uptime, load1/5/15, CPU count
- memory/disk totals and used bytes
- network RX/TX counters
- Docker running/total counts
- AWG peers/online/RX/TX and Xray client count
- `services_json` (per-service container state)
- `enforcer_json` (latest policy state read from the server)
- `error`

Retention is controlled by `RETENTION_DAYS`; cleanup happens during tracker
writes and activity scraping.

### Activity history

- `peers` — current/last state per AWG public key (includes `last_active` and
  `name_source`).
- `samples` — per-peer RX/TX deltas over time.
- `snapshots` — aggregate online/traffic history.
- `events` — connect/disconnect events.

The global activity view uses these tables for the first configured server; the
per-server tracker provides history for every configured server.

## Export/import

Exports are always portable SQLite snapshots regardless of the active backend:

- **SQLite source:** the SQLite backup API creates a transactionally consistent
  snapshot.
- **PostgreSQL source:** all ORM rows are copied into a freshly migrated SQLite
  snapshot and WAL pages are checkpointed before returning the bytes.
- Export validates the snapshot through the ORM model and returns it as
  `amnezia-tower-v<version>-<ts>.db`.

Import validates the uploaded SQLite snapshot and applies it to the active
backend:

- Validation checks the SQLite header/integrity, required tower tables
  (including `job_locks`), `app_id`, and requires `schema_version >=
  TOWER_SCHEMA_VERSION` (lower versions rejected).
- **SQLite target:** the validated candidate is copied over the live database
  with the SQLite backup API and the ORM engine is reinitialized.
- **PostgreSQL target:** all tower table rows are replaced from the snapshot in
  one transaction, PostgreSQL sequences are resynchronized, and the ORM engine
  is reinitialized.
- The running import job and its lock are embedded in the candidate snapshot so
  `GET /api/jobs/{id}` remains available during the swap; stale active jobs from
  the imported data are marked failed and stale locks cleared.
- Active jobs block starting an import and the job holds `database:tower`
  exclusively.

See [database backup and migration](../operations/database-backup.md) for the
operator workflow and [HOWTO](../../HOWTO.md) for setup/run commands.
