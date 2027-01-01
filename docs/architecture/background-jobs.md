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
- `backend/infrastructure/jobs.py` — `JobStore` persists jobs, locks and
  per-job log history in SQLModel ORM tables, runs the progress context
  (`JobContext`), recovers stale jobs, and preserves the import job row/logs
  after a DB replacement.
- `backend/container.py` — provides `JobStore`, a `ThreadPoolExecutor`
  (`JOB_WORKERS`, default 4), and `JobService`.

## Lifecycle

1. `JobService.submit(spec, runner)` claims the job atomically: in one
   transaction it checks every lock target against active (`queued`/`running`)
   jobs, inserts the `jobs` row, inserts `job_locks` rows, writes the initial
   `job_logs` entry (`Queued`), and prunes finished jobs (and their logs) beyond
   the latest 200. A conflicting lock raises HTTP `409`.
2. The runner is submitted to the thread-pool executor. `JobContext.update()`
   sets status `running`, progress `0..99`, the latest message, and appends a
   timestamped `job_logs` entry. `JobContext.log(message, level)` appends a
   detail line (for example target/auth mode, per-service provision outcome or
   warnings) without changing progress; duplicate consecutive entries are
   skipped.
3. Completion stores `success` (progress 100, result JSON) or `failed` (error
   message, timestamps), appends a final `Completed` or error log entry, and
   deletes the job's lock rows.
4. On process startup `recover_jobs()` marks stale `queued`/`running` jobs as
   failed with a restart message, appends a log entry, and clears all lock rows.
5. If a database import replaces the live DB while the import job is running,
   `inject_import_job()` embeds the import job row, locks and current log
   history in the candidate snapshot; `finish_job()` still recreates the row if
   needed so clients can keep polling and reading its log.

### Job log history

Every job has a persistent chronological timeline in `job_logs`:

| Column | Meaning |
|---|---|
| `id` | log entry id |
| `job_id` | owning job (indexed) |
| `ts` | Unix timestamp |
| `level` | `info`, `success`, `warn` or `error` |
| `progress` | optional progress percentage at that step |
| `message` | what happened |

Automatic entries cover queued/start/progress/completion/failure/recovery;
use-case runners add details such as the target and SSH auth mode, saved server
id, probe result, service action, provisioning results per service, imported
schema version, and failure messages. The import job's existing logs are
preserved across the live database swap. Logs contain no passwords/tokens and
are pruned together with jobs beyond the latest 200 finished jobs.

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
- `GET /api/jobs/{id}/logs?limit=N` — persistent job log history in chronological
  order (clamped 1..2000, default 500); `404` if the job does not exist.
- Polling is done in `frontend/src/application/stores/jobs.ts` (Pinia);
  `waitForJob()` resolves when a job reaches `success` or `failed`.
- The Background jobs modal has a **Log** toggle per job showing the timestamped
  level/progress/message timeline; active expanded jobs refresh while open.
- The Add/Edit server modal shows a live progress panel (phase, percentage,
  current message and job logs) while SSH testing, saving and provisioning run;
  the modal is locked against accidental closing during the operation, keeps
  the failure details/log visible on error, and unlocks for retry or close.

## Related

- [HTTP API](../reference/api.md)
- [Architecture overview](overview.md)
