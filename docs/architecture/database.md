# Database

Tower uses one SQLite database (`DASHBOARD_DB`, default `/data/activity.db`)
inside the local Docker volume. Connections enable WAL mode and a busy timeout.

## Tower metadata and versioning

`tower_meta` is a key/value marker table:

| Key | Value |
|---|---|
| `app_id` | `amnezia-tower` |
| `schema_version` | current integer schema version (`2` at time of writing) |

- On startup `init_management_db()` creates missing tables/columns and sets
  `app_id = amnezia-tower`.
- Existing schema versions are never lowered: a database with a higher version
  keeps its version value.
- A database with a different `app_id` is rejected.
- Schema changes must increment `TOWER_SCHEMA_VERSION` in `backend/core.py`
  and add idempotent migrations.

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
  credential JSON (client id/UUID, allowed IP, active/status/blocked reason).
- `jobs` — persisted background job state/progress/messages/results/errors.
  Indexed by target and status.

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

- `peers` — current/last state per AWG public key.
- `samples` — per-peer RX/TX deltas over time.
- `snapshots` — aggregate online/traffic history.
- `events` — connect/disconnect events.

The global activity view uses these tables for the first configured server; the
per-server tracker provides history for every configured server.

## Export/import

- Export uses the SQLite backup API to create a transactionally consistent
  snapshot, validates it, and returns it as `amnezia-tower-v<version>-<ts>.db`.
- Import validates integrity, required tower tables, `app_id`, and requires
  `schema_version >= TOWER_SCHEMA_VERSION` (lower versions rejected).
- Import copies the validated candidate into the live DB with the SQLite backup
  API in a background job; active jobs block starting an import.
- After import, stale queued/running jobs are marked failed and the import job
  result is preserved in the imported database.

See [database backup and migration](../operations/database-backup.md) for the
operator workflow.
