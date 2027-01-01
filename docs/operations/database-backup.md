# Database backup and migration

The tower database can be backed up/restored from the **All servers** page
Database card or through the API. It works for both supported backends
(`DASHBOARD_DB_BACKEND=sqlite` or `postgres`) and contains servers/SSH
credentials, managed keys, panel users, service configs, jobs, history, and
tower metadata.

## Export

- UI: **All servers → Tower database → Export DB**
- API: `GET /api/db/export`
- Implementation:
  - **SQLite source:** the SQLite backup API creates a consistent snapshot
    while the dashboard is running.
  - **PostgreSQL source:** all ORM rows are copied into a freshly migrated
    SQLite snapshot (WAL checkpointed) so exports are portable across backends.
  - The snapshot is validated via the SQLModel ORM before download.
- Filename: `amnezia-tower-v<schema_version>-<UTC timestamp>.db`
- Response headers include `X-Tower-Schema-Version`.
- Export is rejected if a database import job currently locks the DB, or if
  the live DB schema version is below the running panel requirement.

## Import

- UI: **All servers → Tower database → Import DB** (file picker)
- API: `POST /api/db/import` with the raw SQLite snapshot file as request body
  (`Content-Type: application/octet-stream`); returns `202 {"job": ...}`.
- Import requires no other active background jobs; the `database:tower` target
  is locked exclusively during import.
- The uploaded bytes are saved to a temporary file and validated through the
  SQLModel ORM:
  1. SQLite header and `PRAGMA integrity_check` must pass.
  2. Required tower tables must exist (`tower_meta`, `servers`,
     `panel_users`, `panel_user_services`, `jobs`, `job_locks`).
  3. `tower_meta.app_id` must equal `amnezia-tower`.
  4. `tower_meta.schema_version` must be greater than or equal to the running
     panel's `TOWER_SCHEMA_VERSION` (currently `7`). Lower versions are
     rejected; non-tower SQLite files are rejected before the live database is
     touched.
- The running import job and its lock are embedded into the candidate snapshot
  before it is applied so job polling (`GET /api/jobs/{id}`) stays available
  during the swap.
- **SQLite target:** the validated candidate is copied into the live DB with the
  SQLite backup API inside the import background job, the ORM engine is
  reinitialized, and stale queued/running jobs from imported data are marked
  failed.
- **PostgreSQL target:** all tower table rows are replaced from the snapshot in
  one transaction, PostgreSQL serial sequences are resynchronized, the ORM
  engine is reinitialized, and stale jobs/locks are cleaned up.
- Newer schema versions are accepted and their version number is preserved (the
  panel never downgrades a DB version). Importing a DB from a newer panel may
  contain tables/features unknown to older code; on PostgreSQL only tables/columns
  known to the current SQLModel metadata are copied (run the newer panel's
  Alembic migrations if needed).
- After success the UI reloads; use **Refresh** on views if needed.

## Switching backends

The export format is always a portable SQLite snapshot, so moving between
SQLite and PostgreSQL is:

1. Export the database from the current backend (**Servers → Tower database →
   Export DB**).
2. Switch the active backend (`make start-postgres` or `make start-sqlite`,
   or change `DASHBOARD_DB_BACKEND` and restart). Alembic migrations run
   automatically on startup.
3. Import the exported `.db` on the new backend. The UI reloads with the
   imported data.

See [`HOWTO.md`](../../HOWTO.md) for the complete setup/run guide.

## Moving the tower

Use Export on the old panel, install/run the same or newer Amnezia Tower
version on the new panel, then Import the exported DB. If the panel will run on
another machine, remember that the exported DB contains credentials/tokens;
transfer and store it securely outside Git.

## Related

- [Database schema and migration internals](../architecture/database.md)
- [HTTP API](../reference/api.md)
- [Database configuration reference](../reference/configuration.md)
