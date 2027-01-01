# Background jobs and locking

Long-running actions run as persisted background jobs instead of blocking the
HTTP request. The API returns HTTP `202` with `{"job": ...}` (for start
endpoints) or `{"job": ...}` alongside entity data where applicable.

## Components

- `backend/domain/models.py` — `JobSpec` and `LockTarget` Pydantic models
  declare a job's kind/action/primary target and affected locks; request/action
  models validate the payload before the job is created.
- `backend/application/jobs.py` — `JobService` submits jobs through the
  injected executor, checks locks, exposes job queries/wait helpers, and logs
  job queuing/completion/failures.
- `backend/infrastructure/jobs.py` — `JobStore` persists jobs/locks in SQLModel
  ORM tables, runs the progress context (`JobContext`), recovers stale jobs, and
  preserves the import job row after a DB replacement.
- `backend/container.py` — provides `JobStore`, a `ThreadPoolExecutor`
  (`JOB_WORKERS`, default 4), and `JobService`.

## Lifecycle

1. `JobService.submit(spec, runner)` claims the job atomically: in one
   transaction it checks every lock target against active (`queued`/`running`)
   jobs, inserts the `jobs` row, inserts `job_locks` rows, and prunes finished
   jobs beyond the latest 200. A conflicting lock raises HTTP `409`.
2. The runner is submitted to the thread-pool executor. `JobContext.update()`
   sets status `running`, progress `0..99`, and the latest message.
3. Completion stores `success` (progress 100, result JSON) or `failed` (error
   message, timestamps) and deletes the job's lock rows.
4. On process startup `recover_jobs()` marks stale `queued`/`running` jobs as
   failed with a restart message and clears all lock rows.
5. If a database import replaces the live DB while the import job is running,
   `finish_job()` recreates the job row in the imported DB so clients can still
   poll it.

Each job response includes a `locks` array of
`{"target_type": ..., "target_key": ...}` entries; the primary
`target_type`/`target_key` columns remain for display compatibility.

## Target locks

Lock keys are `target_type`, `target_key`. The `job_locks` composite primary key
makes claiming exclusive even across threads/processes; a job may hold several
locks at once:

| Target type | Key | Covers |
|---|---|---|
| `server` | `<server_id>` (or `new` for create) | server create/update/delete/probe/install/provision; raw user mutations and service actions also hold the server lock |
| `service` | `<server_id>:<service>` | service actions/config updates; raw user create/reset/rename/delete/config; panel-user AWG/Xray sync jobs |
| `user` | `<panel_user_id>` | panel user create/update/delete/sync/reconcile |
| `config` | `<server_id>:<service>:<user_or_client_id>` | raw-user config and panel-user config/link generation |
| `database` | `tower` | tower DB import (exclusive) and export (checked synchronously) |
| `cloudflare` | `global` | global Cloudflare Worker health test |

Examples:

- Raw-user config generation locks the server, protocol service, and config key
  while it probes SSH/generates config.
- Panel-user sync locks `user:<id>` plus `server:<sid>` and
  `service:<sid>:awg|xray` for each AWG/Xray assignment, so server/service work
  cannot race the account change.
- Service config updates (`PATCH/POST /services/{service}`) are synchronous
  local DB writes but check `server` and `service` locks first and return `409`
  if either is busy.
- Database import is exclusive: it additionally requires no other active jobs,
  and its job claims `database:tower`.

`check_locked()`/`check_locks()` return HTTP `409` with the active job id and
message. The UI disables locked rows/cards/buttons and shows progress via the
Jobs tray/modal; `activeJobFor()` matches any lock in a job's `locks` array.

## Job-controlled actions

- Server: create (`POST /api/servers`), probe, install AWG, update (`PATCH`),
  delete, provision.
- Services: install/configure/apply/reinstall, start/stop/restart, Cloudflare
  origin sync/deploy/test (per-server and global deploy/test). Container logs are
  fetched synchronously via `GET /api/servers/{id}/services/{service}/logs`
  (not a job and never stored in job results/DB).
- Raw server users (AWG/Xray): create, config/QR, reset keys/UUID, rename,
  delete.
- Panel users: create/update/delete/sync and config/link generation.
- Database: import (export downloads immediately; it checks the lock).
- Local instant operations (for example saving a Cloudflare/Telegram/DNS config
  to the tower database or updating panel-user fields before the sync job starts) remain
  synchronous.

## API

- `GET /api/jobs?limit=N` — recent jobs (clamped 1..200).
- `GET /api/jobs/{id}` — job state, locks, and parsed `result` if finished.
- Polling is done in `frontend/src/application/stores/jobs.ts` (Pinia);
  `waitForJob()` resolves when a job reaches `success` or `failed`.

## Related

- [HTTP API](../reference/api.md)
- [Architecture overview](overview.md)
