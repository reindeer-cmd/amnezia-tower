# Database backup and migration

The tower database (SQLite) can be exported from the **All servers** page
Database card or through the API. It contains servers/SSH credentials, managed
keys, panel users, service configs, jobs, history, and tower metadata.

## Export

- UI: **All servers → Tower database → Export DB**
- API: `GET /api/db/export`
- Implementation: SQLite backup API creates a consistent snapshot while the
  dashboard is running; the snapshot is validated via the SQLModel ORM before
  download.
- Filename: `amnezia-tower-v<schema_version>-<UTC timestamp>.db`
- Response headers include `X-Tower-Schema-Version`.
- Export is rejected if a database import job currently locks the DB, or if
  the live DB schema version is below the running panel requirement.

## Import

- UI: **All servers → Tower database → Import DB** (file picker)
- API: `POST /api/db/import` with the raw SQLite file as request body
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
     panel's `TOWER_SCHEMA_VERSION` (currently `3`). Lower versions are
     rejected; non-tower SQLite files are rejected before the live database is
     touched.
- A valid candidate is copied into the live DB with the SQLite backup API
  inside the import background job, the ORM engine is reinitialized, and stale
  queued/running jobs from imported data are marked failed.
- Newer schema versions are accepted and their version number is preserved (the
  panel never downgrades a DB version). Importing a DB from a newer panel may
  contain tables/features unknown to older code.
- After success the UI reloads; use **Refresh** on views if needed.

## Moving the tower

Use Export on the old panel, install/run the same or newer Amnezia Tower
version on the new panel, then Import the exported DB. If the panel will run on
another machine, remember that the exported DB contains credentials/tokens;
transfer and store it securely outside Git.

## Related

- [Database schema and metadata](../architecture/database.md)
- [HTTP API](../reference/api.md)
