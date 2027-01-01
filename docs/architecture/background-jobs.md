# Background jobs and locking

Long-running actions run as persisted background jobs instead of blocking the
HTTP request. The API returns HTTP `202` with `{"job": ...}` (for start
endpoints) or `{"job": ...}` alongside entity data where applicable.

## Lifecycle

1. `start_job()` inserts a `queued` row in `jobs`, checks the target lock, and
   starts a daemon thread.
2. `JobContext.update(progress, message)` sets status `running`, stores
   progress `0..99`, and appends the message.
3. Completion stores `success` (progress 100, result JSON) or `failed`
   (error message, timestamps).
4. On process startup `recover_jobs()` marks stale `queued`/`running` jobs as
   failed with a restart message.
5. If a database import replaces the live DB while the import job is running,
   `_finish_job()` recreates the job row in the imported DB so clients can
   still poll it.

Old finished jobs are pruned beyond the latest 200 rows.

## Target locks

Lock keys are `target_type`, `target_key`:

| Target type | Key | Covers |
|---|---|---|
| `server` | `<server_id>` | server edit/delete/probe/install/provision and raw user routes |
| `service` | `<server_id>:<service>` | service config/action; raw user create/config/reset/rename/delete |
| `user` | `<panel_user_id>` | panel user create/update/sync/delete |
| `config` | `<server_id>:<service>:<user_id>` | panel-user config/link generation |
| `database` | `tower` | tower DB import/export |

`check_locked()` returns HTTP `409` with the active job id/message. The UI
disables locked rows/cards/buttons and shows progress via the Jobs tray/modal.

## Job-controlled actions

- Server: probe, install AWG, update (`PATCH`), delete, provision.
- Services: install/configure/apply/reinstall, start/stop/restart, logs,
  Cloudflare origin sync/deploy/test.
- Raw server users (AWG/Xray): create, config/QR, reset keys/UUID, rename,
  delete.
- Panel users: create/update/delete/sync and config/link generation.
- Database: import (export downloads immediately; it checks the lock).
- Local instant operations (for example saving a Cloudflare/Telegram config to
  SQLite) remain synchronous.

## API

- `GET /api/jobs?limit=N` — recent jobs.
- `GET /api/jobs/{id}` — job state plus parsed result if finished.
- Polling is done in `static/js/jobs.js`; `waitForJob()` resolves when a job
  reaches `success` or `failed`.

## Related

- [HTTP API](../reference/api.md)
- [Architecture overview](overview.md)
