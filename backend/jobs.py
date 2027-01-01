"""Background job queue with progress, persisted in SQLite.

Every long-running panel action (server provisioning, service install/actions,
panel user sync, config generation) runs here. Jobs target an item
(server/service/user/config) and lock that item until the job finishes.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

from . import core as _core
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v

_START_LOCK = threading.Lock()
ACTIVE_STATUSES = ("queued", "running")


def _row_to_job(row: Any, include_result: bool = False) -> dict[str, Any]:
    job = {
        "id": int(row["id"]),
        "kind": row["kind"],
        "target_type": row["target_type"],
        "target_key": row["target_key"],
        "target": f"{row['target_type']}:{row['target_key']}",
        "action": row["action"],
        "status": row["status"],
        "progress": int(row["progress"] or 0),
        "message": row["message"] or "",
        "error": row["error"],
        "created_at": int(row["created_at"] or 0),
        "started_at": int(row["started_at"] or 0) if row["started_at"] else None,
        "finished_at": int(row["finished_at"] or 0) if row["finished_at"] else None,
    }
    raw = row["result_json"] if "result_json" in row.keys() else ""
    if include_result:
        try:
            job["result"] = json.loads(raw) if raw else None
        except Exception:
            job["result"] = None
    else:
        job["has_result"] = bool(raw)
    return job


def recover_jobs(db_path: str) -> None:
    conn = _connect(db_path)
    try:
        conn.execute(
            "UPDATE jobs SET status='failed', error=COALESCE(error, 'Dashboard restarted while job was running'), "
            "finished_at=? WHERE status IN ('queued','running')",
            (int(time.time()),),
        )
        conn.commit()
    finally:
        conn.close()


def active_job(db_path: str, target_type: str, target_key: str | None = None) -> dict[str, Any] | None:
    conn = _connect(db_path)
    try:
        if target_key is None:
            row = conn.execute(
                "SELECT * FROM jobs WHERE target_type=? AND status IN ('queued','running') ORDER BY id DESC LIMIT 1",
                (target_type,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM jobs WHERE target_type=? AND target_key=? AND status IN ('queued','running') ORDER BY id DESC LIMIT 1",
                (target_type, str(target_key)),
            ).fetchone()
        return _row_to_job(row) if row else None
    finally:
        conn.close()


def check_locked(db_path: str, target_type: str, target_key: str) -> None:
    job = active_job(db_path, target_type, str(target_key))
    if job:
        raise ManagementError(
            f"{target_type} '{target_key}' is busy: {job.get('message') or job.get('action')} (job #{job['id']})",
            409,
        )


def get_job(db_path: str, job_id: int, include_result: bool = True) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (int(job_id),)).fetchone()
        if row is None:
            raise ManagementError("Job not found", 404)
        return _row_to_job(row, include_result=include_result)
    finally:
        conn.close()


def list_jobs(db_path: str, limit: int = 30) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [_row_to_job(r) for r in rows]
    finally:
        conn.close()


class JobContext:
    def __init__(self, db_path: str, job_id: int):
        self.db_path = db_path
        self.job_id = job_id

    def update(self, progress: int, message: str) -> None:
        progress = max(0, min(99, int(progress)))
        conn = _connect(self.db_path)
        try:
            conn.execute(
                "UPDATE jobs SET status='running', progress=?, message=?, started_at=COALESCE(started_at, ?) WHERE id=?",
                (progress, str(message)[:500], int(time.time()), self.job_id),
            )
            conn.commit()
        finally:
            conn.close()

    progress = update


def _finish_job(db_path: str, job_id: int, status: str, result: Any = None,
                error: str | None = None, meta: dict[str, Any] | None = None) -> None:
    conn = _connect(db_path)
    try:
        now = int(time.time())
        result_json = json.dumps(result, default=str) if result is not None else ""
        if status == "success":
            cur = conn.execute(
                "UPDATE jobs SET status=?, progress=100, message=?, result_json=?, error=NULL, finished_at=? WHERE id=?",
                (status, "Completed", result_json, now, job_id),
            )
        else:
            cur = conn.execute(
                "UPDATE jobs SET status=?, message=?, error=?, finished_at=? WHERE id=?",
                (status, error or "Failed", error, now, job_id),
            )
        if cur.rowcount == 0:
            # The database may have been replaced by an import job; keep the
            # job visible in the imported database so clients can poll it.
            m = meta or {}
            conn.execute(
                """INSERT OR REPLACE INTO jobs
                   (id, kind, target_type, target_key, action, status, progress, message,
                    result_json, error, created_at, started_at, finished_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    int(job_id), m.get("kind") or "database", m.get("target_type") or "database",
                    m.get("target_key") or "tower", m.get("action") or "import-db",
                    status, 100 if status == "success" else 0,
                    "Completed" if status == "success" else (error or "Failed"),
                    result_json, None if status == "success" else error,
                    int(m.get("created_at") or now), int(m.get("started_at") or now), now,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _run_job(db_path: str, job_id: int, runner: Callable[[JobContext], Any]) -> None:
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT kind, target_type, target_key, action, created_at, started_at FROM jobs WHERE id=?",
            (int(job_id),),
        ).fetchone()
        meta = dict(row) if row is not None else None
    finally:
        conn.close()
    ctx = JobContext(db_path, job_id)
    ctx.update(0, "Starting…")
    try:
        result = runner(ctx)
        _finish_job(db_path, job_id, "success", result=result, meta=meta)
    except Exception as exc:  # noqa: BLE001
        _finish_job(db_path, job_id, "failed", error=str(exc)[:1000], meta=meta)


def start_job(db_path: str, *, target_type: str, target_key: str, action: str, kind: str,
              runner: Callable[[JobContext], Any]) -> dict[str, Any]:
    with _START_LOCK:
        check_locked(db_path, target_type, str(target_key))
        now = int(time.time())
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """INSERT INTO jobs (kind, target_type, target_key, action, status, progress, message, created_at)
                   VALUES (?,?,?,?,'queued',0,'Queued',?)""",
                (kind, target_type, str(target_key), action, now),
            )
            job_id = int(cur.lastrowid)
            conn.execute("DELETE FROM jobs WHERE status IN ('success','failed') AND id NOT IN "
                         "(SELECT id FROM jobs ORDER BY id DESC LIMIT 200)")
            conn.commit()
        finally:
            conn.close()
    thread = threading.Thread(target=_run_job, args=(db_path, job_id, runner), daemon=True, name=f"job-{job_id}")
    thread.start()
    return get_job(db_path, job_id, include_result=False)
