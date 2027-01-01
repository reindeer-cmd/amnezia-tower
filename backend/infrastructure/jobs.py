"""Persisted background jobs, progress and multi-entity locking (SQLModel ORM).

Application use cases submit jobs through the application ``JobService`` and
this store handles persistence, locks, progress and recovery.

Locking model
-------------
A job declares one or more ``(target_type, target_key)`` locks. The
``job_locks`` table has a composite primary key on ``(target_type, target_key)``
and lock rows are inserted in the same transaction as the job row. If another
active job already holds a lock, the unique constraint rejects the insert and
the transaction rolls back into an HTTP 409 error. Locks are deleted when the
job finishes.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Iterable

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from ..domain.errors import AppError
from . import orm

_LOG = logging.getLogger("amnezia.jobs")
ACTIVE_STATUSES = ("queued", "running")
_LOG_LEVELS = {"info", "success", "warn", "error"}


def _normalize_log_level(level: Any) -> str:
    value = str(level or "info").strip().lower()
    if value == "warning":
        value = "warn"
    return value if value in _LOG_LEVELS else "info"


def _append_log(
    session: Any,
    job_id: int,
    level: str,
    message: str,
    progress: int | None = None,
) -> None:
    msg = str(message if message is not None else "").strip()[:1000] or "—"
    lvl = _normalize_log_level(level)
    pct = None if progress is None else max(0, min(100, int(progress)))
    last = session.exec(
        select(orm.JobLog)
        .where(orm.JobLog.job_id == int(job_id))
        .order_by(orm.JobLog.id.desc())
        .limit(1)
    ).first()
    if last is not None and last.message == msg and last.level == lvl and last.progress == pct:
        return
    session.add(orm.JobLog(
        job_id=int(job_id),
        ts=int(time.time()),
        level=lvl,
        progress=pct,
        message=msg,
    ))


def _normalize_locks(
    locks: Iterable[Any] | None,
    primary_type: str | None = None,
    primary_key: str | None = None,
) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(target_type: Any, target_key: Any) -> None:
        tt = str(target_type or "").strip()
        tk = str(target_key if target_key is not None else "").strip()
        if not tt or not tk:
            return
        pair = (tt, tk)
        if pair not in seen:
            seen.add(pair)
            result.append(pair)

    if primary_type is not None and primary_key is not None:
        add(primary_type, primary_key)
    for item in locks or []:
        if isinstance(item, dict):
            add(item.get("target_type"), item.get("target_key"))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            add(item[0], item[1])
        else:
            add(getattr(item, "target_type", None), getattr(item, "target_key", None))
    if not result:
        raise AppError("A background job must declare at least one entity lock", 500)
    return result


def _ordered_locks(job: Any, locks: list[dict[str, str]] | None) -> list[dict[str, str]]:
    primary = {"target_type": job.target_type, "target_key": job.target_key}
    if not locks:
        return [primary]
    result = [primary] if any(
        x["target_type"] == primary["target_type"] and x["target_key"] == primary["target_key"]
        for x in locks
    ) else []
    for item in locks:
        if item in result:
            continue
        result.append(item)
    if not result:
        result = [primary, *locks]
    return result


def _job_to_dict(job: Any, locks: list[dict[str, str]] | None = None,
                 include_result: bool = False) -> dict[str, Any]:
    data = {
        "id": int(job.id),
        "kind": job.kind,
        "target_type": job.target_type,
        "target_key": job.target_key,
        "target": f"{job.target_type}:{job.target_key}",
        "action": job.action,
        "status": job.status,
        "progress": int(job.progress or 0),
        "message": job.message or "",
        "error": job.error,
        "created_at": int(job.created_at or 0),
        "started_at": int(job.started_at) if job.started_at else None,
        "finished_at": int(job.finished_at) if job.finished_at else None,
        "locks": _ordered_locks(job, locks),
    }
    raw = job.result_json or ""
    if include_result:
        try:
            data["result"] = json.loads(raw) if raw else None
        except Exception:
            data["result"] = None
    else:
        data["has_result"] = bool(raw)
    return data


class JobStore:
    """SQLModel-backed job store with atomic multi-target lock claims."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def _locks_map(self, session: Any, job_ids: list[int]) -> dict[int, list[dict[str, str]]]:
        if not job_ids:
            return {}
        rows = session.exec(select(orm.JobLock).where(orm.JobLock.job_id.in_(job_ids))).all()
        mapping: dict[int, list[dict[str, str]]] = {}
        for row in rows:
            mapping.setdefault(int(row.job_id), []).append({
                "target_type": row.target_type,
                "target_key": row.target_key,
            })
        return mapping

    def get_job_meta(self, job_id: int) -> dict[str, Any] | None:
        with orm.session_scope(self.db_path) as session:
            job = session.get(orm.Job, int(job_id))
            if job is None:
                return None
            return {
                "kind": job.kind,
                "target_type": job.target_type,
                "target_key": job.target_key,
                "action": job.action,
                "created_at": job.created_at,
                "started_at": job.started_at,
            }

    def get_job(self, job_id: int, include_result: bool = True) -> dict[str, Any]:
        with orm.session_scope(self.db_path) as session:
            job = session.get(orm.Job, int(job_id))
            if job is None:
                raise AppError("Job not found", 404)
            locks = self._locks_map(session, [int(job_id)]).get(int(job_id))
            return _job_to_dict(job, locks=locks, include_result=include_result)

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with orm.session_scope(self.db_path) as session:
            jobs = session.exec(select(orm.Job).order_by(orm.Job.id.desc()).limit(int(limit))).all()
            ids = [int(j.id) for j in jobs if j.id is not None]
            locks_map = self._locks_map(session, ids)
            return [
                _job_to_dict(j, locks=locks_map.get(int(j.id)), include_result=False)
                for j in jobs
            ]

    def list_active_jobs(self) -> list[dict[str, Any]]:
        with orm.session_scope(self.db_path) as session:
            jobs = session.exec(
                select(orm.Job)
                .where(orm.Job.status.in_(ACTIVE_STATUSES))
                .order_by(orm.Job.id.desc())
            ).all()
            ids = [int(j.id) for j in jobs if j.id is not None]
            locks_map = self._locks_map(session, ids)
            return [
                _job_to_dict(j, locks=locks_map.get(int(j.id)), include_result=False)
                for j in jobs
            ]

    def _active_for_lock(self, session: Any, target_type: str, target_key: str | None) -> Any | None:
        lock_stmt = select(orm.JobLock.job_id).where(orm.JobLock.target_type == target_type)
        if target_key is not None:
            lock_stmt = lock_stmt.where(orm.JobLock.target_key == str(target_key))
        lock_ids = session.exec(lock_stmt).all()
        job_ids = [int(x) for x in lock_ids]
        if job_ids:
            job = session.exec(
                select(orm.Job)
                .where(orm.Job.id.in_(job_ids), orm.Job.status.in_(ACTIVE_STATUSES))
                .order_by(orm.Job.id.desc())
                .limit(1)
            ).first()
            if job is not None:
                return job
        # Fallback for rows created without lock metadata.
        fallback = select(orm.Job).where(orm.Job.status.in_(ACTIVE_STATUSES))
        if target_key is not None:
            fallback = fallback.where(
                orm.Job.target_type == target_type,
                orm.Job.target_key == str(target_key),
            )
        else:
            fallback = fallback.where(orm.Job.target_type == target_type)
        fallback = fallback.where(
            orm.Job.id.notin_(select(orm.JobLock.job_id))
        ).order_by(orm.Job.id.desc()).limit(1)
        return session.exec(fallback).first()

    def active_job(self, target_type: str, target_key: str | None = None) -> dict[str, Any] | None:
        with orm.session_scope(self.db_path) as session:
            job = self._active_for_lock(session, target_type, target_key)
            if job is None:
                return None
            locks = self._locks_map(session, [int(job.id)]).get(int(job.id))
            return _job_to_dict(job, locks=locks, include_result=False)

    def _busy_error(self, target_type: str, target_key: str, job: Any) -> AppError:
        msg = job.message or job.action or "job running"
        return AppError(
            f"{target_type} '{target_key}' is busy: {msg} (job #{job.id})",
            409,
        )

    def check_locked(self, target_type: str, target_key: str) -> None:
        with orm.session_scope(self.db_path) as session:
            job = self._active_for_lock(session, target_type, str(target_key))
            if job is not None:
                raise self._busy_error(target_type, str(target_key), job)

    def check_locks(self, locks: Iterable[Any]) -> None:
        normalized = _normalize_locks(locks)
        for target_type, target_key in normalized:
            self.check_locked(target_type, target_key)

    def claim_job(
        self,
        *,
        kind: str,
        target_type: str,
        target_key: str,
        action: str,
        locks: Iterable[Any] | None = None,
        exclusive: bool = False,
    ) -> int:
        """Atomically verify locks and insert the job plus lock rows."""
        normalized = _normalize_locks(locks, target_type, target_key)
        try:
            with orm.session_scope(self.db_path) as session:
                if exclusive:
                    active = session.exec(
                        select(orm.Job)
                        .where(orm.Job.status.in_(ACTIVE_STATUSES))
                        .order_by(orm.Job.id.desc())
                        .limit(1)
                    ).first()
                    if active is not None:
                        raise AppError(
                            f"Wait for active job #{active.id} to finish before starting this action",
                            409,
                        )
                for lock_type, lock_key in normalized:
                    conflict = self._active_for_lock(session, lock_type, lock_key)
                    if conflict is not None:
                        raise self._busy_error(lock_type, lock_key, conflict)
                now = int(time.time())
                job = orm.Job(
                    kind=kind,
                    target_type=target_type,
                    target_key=str(target_key),
                    action=action,
                    status="queued",
                    progress=0,
                    message="Queued",
                    result_json="",
                    created_at=now,
                )
                session.add(job)
                session.flush()
                job_id = int(job.id)
                for lock_type, lock_key in normalized:
                    session.add(orm.JobLock(
                        job_id=job_id,
                        target_type=lock_type,
                        target_key=lock_key,
                    ))
                session.flush()
                _append_log(session, job_id, "info", "Queued", 0)
                finished_ids = session.exec(
                    select(orm.Job.id)
                    .where(orm.Job.status.in_(("success", "failed")))
                    .order_by(orm.Job.id.desc())
                    .offset(200)
                ).all()
                old_ids = [int(x) for x in finished_ids if x is not None]
                if old_ids:
                    session.execute(delete(orm.JobLog).where(orm.JobLog.job_id.in_(old_ids)))
                    session.execute(delete(orm.Job).where(orm.Job.id.in_(old_ids)))
                session.commit()
                return job_id
        except IntegrityError as exc:
            # Another transaction claimed one of the locks first; report the
            # current active job for that lock.
            with orm.session_scope(self.db_path) as session:
                for lock_type, lock_key in normalized:
                    conflict = self._active_for_lock(session, lock_type, lock_key)
                    if conflict is not None:
                        raise self._busy_error(lock_type, lock_key, conflict) from exc
            raise AppError("One of the target entities is busy", 409) from exc

    def update_job(self, job_id: int, progress: int, message: str) -> None:
        progress = max(0, min(99, int(progress)))
        message = str(message)[:500]
        with orm.session_scope(self.db_path) as session:
            job = session.get(orm.Job, int(job_id))
            if job is None:
                return
            job.status = "running"
            job.progress = progress
            job.message = message
            if not job.started_at:
                job.started_at = int(time.time())
            session.add(job)
            _append_log(session, job_id, "info", message, progress)
            session.commit()

    def log_job(
        self,
        job_id: int,
        message: str,
        level: str = "info",
        progress: int | None = None,
    ) -> None:
        with orm.session_scope(self.db_path) as session:
            job = session.get(orm.Job, int(job_id))
            if job is None:
                return
            _append_log(session, job_id, level, message, progress)
            session.commit()

    def get_job_logs(self, job_id: int, limit: int = 500) -> list[dict[str, Any]]:
        with orm.session_scope(self.db_path) as session:
            job = session.get(orm.Job, int(job_id))
            if job is None:
                raise AppError("Job not found", 404)
            rows = session.exec(
                select(orm.JobLog)
                .where(orm.JobLog.job_id == int(job_id))
                .order_by(orm.JobLog.id.desc())
                .limit(max(1, min(int(limit), 2000)))
            ).all()
            return [
                {
                    "id": int(row.id),
                    "job_id": int(row.job_id),
                    "ts": int(row.ts),
                    "level": row.level,
                    "progress": row.progress,
                    "message": row.message,
                }
                for row in reversed(rows)
            ]

    def finish_job(
        self,
        job_id: int,
        status: str,
        result: Any = None,
        error: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        with orm.session_scope(self.db_path) as session:
            now = int(time.time())
            result_json = json.dumps(result, default=str) if result is not None else ""
            job = session.get(orm.Job, int(job_id))
            if job is None:
                # The database may have been replaced by an import job; keep
                # the job visible in the imported database.
                m = meta or {}
                job = orm.Job(
                    id=int(job_id),
                    kind=m.get("kind") or "database",
                    target_type=m.get("target_type") or "database",
                    target_key=m.get("target_key") or "tower",
                    action=m.get("action") or "import-db",
                    status=status,
                    progress=100 if status == "success" else 0,
                    message="Completed" if status == "success" else (error or "Failed"),
                    result_json=result_json,
                    error=None if status == "success" else error,
                    created_at=int(m.get("created_at") or now),
                    started_at=m.get("started_at") or now,
                    finished_at=now,
                )
                session.add(job)
                recreated = True
            else:
                job.status = status
                job.finished_at = now
                if status == "success":
                    job.progress = 100
                    job.message = "Completed"
                    job.result_json = result_json
                    job.error = None
                else:
                    job.message = error or "Failed"
                    job.error = error
                session.add(job)
                recreated = False
            if status == "success":
                _append_log(session, job_id, "success", "Completed", 100)
            else:
                _append_log(session, job_id, "error", error or "Failed", int(job.progress or 0))
            session.execute(delete(orm.JobLock).where(orm.JobLock.job_id == int(job_id)))
            session.commit()
        if recreated:
            # PostgreSQL sequences need to follow an explicit-id row inserted
            # after an import replaced the database contents.
            orm.reset_sequences(self.db_path)

    def recover_jobs(self, keep_job_id: int | None = None) -> None:
        with orm.session_scope(self.db_path) as session:
            now = int(time.time())
            active = session.exec(
                select(orm.Job).where(orm.Job.status.in_(ACTIVE_STATUSES))
            ).all()
            for job in active:
                if keep_job_id is not None and int(job.id) == int(keep_job_id):
                    continue
                job.status = "failed"
                job.error = job.error or "Dashboard restarted while job was running"
                job.message = job.error
                job.finished_at = now
                session.add(job)
                _append_log(
                    session,
                    int(job.id),
                    "error",
                    job.error,
                    int(job.progress or 0),
                )
            if keep_job_id is not None:
                session.execute(
                    delete(orm.JobLock).where(orm.JobLock.job_id != int(keep_job_id))
                )
            else:
                session.execute(delete(orm.JobLock))
            session.commit()


class JobContext:
    """Progress reporter passed to background job runners."""

    def __init__(self, db_path: str, job_id: int, logger: logging.Logger | None = None) -> None:
        self.db_path = db_path
        self.job_id = int(job_id)
        self.store = JobStore(db_path)
        self.logger = logger or _LOG

    def update(self, progress: int, message: str) -> None:
        self.store.update_job(self.job_id, progress, message)
        self.logger.debug("job #%s progress=%s%% message=%s", self.job_id, int(progress), message)

    def log(self, message: str, level: str = "info") -> None:
        """Append a detail entry to the persisted job history without changing progress."""
        self.store.log_job(self.job_id, message, level=level)
        self.logger.debug("job #%s log [%s] %s", self.job_id, level, message)

    progress = update


def run_job_callable(
    store: JobStore,
    job_id: int,
    runner: Callable[[JobContext], Any],
    logger: logging.Logger | None = None,
) -> None:
    log = logger or _LOG
    meta = store.get_job_meta(job_id)
    ctx = JobContext(store.db_path, job_id, logger=log)
    ctx.update(0, "Starting…")
    try:
        result = runner(ctx)
        store.finish_job(job_id, "success", result=result, meta=meta)
        log.info("job #%s succeeded action=%s", job_id, (meta or {}).get("action"))
    except Exception as exc:  # noqa: BLE001
        message = getattr(exc, "message", str(exc)) or exc.__class__.__name__
        store.finish_job(job_id, "failed", error=str(message)[:1000], meta=meta)
        if isinstance(exc, AppError):
            log.warning("job #%s failed action=%s: %s", job_id, (meta or {}).get("action"), message)
        else:
            log.exception("job #%s crashed action=%s", job_id, (meta or {}).get("action"))


__all__ = [
    "JobStore",
    "JobContext",
    "ACTIVE_STATUSES",
    "run_job_callable",
]
