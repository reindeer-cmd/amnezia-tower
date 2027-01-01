# Database

Tower uses one SQLite database (`DASHBOARD_DB`, default `/data/activity.db`)
inside the local Docker volume. All application data access uses
**SQLModel/SQLAlchemy** ORM models and sessions defined in
`backend/infrastructure/orm.py`; backend modules do not execute raw SQL data
queries. SQLite connections enable WAL mode and a busy timeout via connection
hook, and idempotent DDL migrations are applied at startup.

## Tower metadata and versioning

`tower_meta` is a key/value marker table:

| Key | Value |
|---|---|
| `app_id` | `amnezia-tower` |
| `schema_version` | current integer schema version (`3` at time of writing) |

- On startup `initialize_database()` (in `backend/infrastructure/orm.py`) creates
  missing tables from the SQLModel metadata, applies idempotent column DDL
  migrations, and sets `app_id = amnezia-tower`.
- Existing schema versions are never lowered: a database with a higher version
  keeps its version value.
- A database with a different `app_id` is rejected.
- Schema changes must increment `TOWER_SCHEMA_VERSION` in
  `backend/domain/constants.py` and add idempotent migrations in
  `backend/infrastructure/orm.py`.
- Current migration from v2 adds the `job_locks` table and bumps the version to
  `3`.

## ORM models

SQLModel table classes in `orm.py` mirror the tables below:
`TowerMeta`, `Server`, `ManagedClient`, `ServerService`, `Job`, `JobLock`,
`PanelUser`, `PanelUserService`, `CloudflareSetting`, `ServerHistory`, `Peer`,
`Sample`, `Snapshot`, `Event`.

- Engines are cached per absolute DB path and sessions are created with
  `Session` from SQLModel (`session_scope(db_path)`); SQLite uses
  `check_same_thread=False` and a 15s timeout so worker threads can share an
  engine safely.
- Use ORM queries (`select`, `session.get`, `session.add`, `session.delete`) and
  SQLAlchemy expression filters/aggregations. Do not add raw SQL data queries.
- Only connection PRAGMAs (`journal_mode=WAL`, `busy_timeout`), DDL migrations,
  and the SQLite backup API used by DB export/import operate below the ORM.

## Tables

### Server management

- `servers` — SSH connection fields (password stored locally only), AWG/Xray
  container names, client endpoint overrides, DNS, probe status/detected port/
  public key/subnet, tracker status (`tracker_reachable`, `last_seen`,
  `tracker_error`), timestamps.
- `managed_clients` — private keys/PSKs for AWG users created by the tower so
  configs/QRs can be regenerated.
- `server_services` — per-server service enable/config JSON.
- `cloudflare_settings` — per-server Cloudflare config (legacy global row id 1
  seeds servers); stores API token internally, never returned by public API.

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
writes and legacy activity scraping.

### Legacy activity history

- `peers` — current/last state per AWG public key (includes `last_active` and
  `name_source`).
- `samples` — per-peer RX/TX deltas over time.
- `snapshots` — aggregate online/traffic history.
- `events` — connect/disconnect events.

The global activity view uses these tables for the first configured server; the
per-server tracker provides history for every configured server.

## Export/import

- Export uses the SQLite backup API to create a transactionally consistent
  snapshot, validates it through the ORM model, and returns it as
  `amnezia-tower-v<version>-<ts>.db`.
- Import validates integrity, required tower tables (including `job_locks`),
  `app_id`, and requires `schema_version >= TOWER_SCHEMA_VERSION` (lower
  versions rejected).
- Import copies the validated candidate into the live DB with the SQLite backup
  API in a background job; active jobs block starting an import and the job
  holds `database:tower` exclusively.
- After import the ORM engine is reinitialized, stale queued/running jobs from
  the imported database are marked failed, and the import job result is
  preserved in the imported database so clients can still poll it.

See [database backup and migration](../operations/database-backup.md) for the
operator workflow.
