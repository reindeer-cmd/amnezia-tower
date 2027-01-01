"""Application job service: typed specs, lock checks, executor injection."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Executor
from typing import Any, Callable, Iterable

from ..domain.errors import AppError
from ..domain.models import JobSpec, LockTarget
from ..infrastructure.jobs import JobContext, JobStore, run_job_callable


class JobService:
    """Submit and query persisted background jobs through an injected executor."""

    def __init__(self, store: JobStore, executor: Executor) -> None:
        self.store = store
        self.executor = executor
        self.logger = logging.getLogger("amnezia.jobs")
        self._lock = threading.Lock()
        self._futures: set[Any] = set()

    @property
    def db_path(self) -> str:
        return self.store.db_path

    def submit(self, spec: JobSpec, runner: Callable[[JobContext], Any]) -> dict[str, Any]:
        job_id = self.store.claim_job(
            kind=spec.kind,
            target_type=spec.target_type,
            target_key=spec.target_key,
            action=spec.action,
            locks=spec.locks,
            exclusive=spec.exclusive,
        )
        try:
            future = self.executor.submit(
                run_job_callable, self.store, job_id, runner, self.logger
            )
        except Exception as exc:  # noqa: BLE001
            self.store.finish_job(job_id, "failed", error=f"Could not start job worker: {exc}")
            raise AppError("Could not start background job worker", 500) from exc
        with self._lock:
            self._futures.add(future)

        def _done(fut: Any) -> None:
            with self._lock:
                self._futures.discard(fut)

        future.add_done_callback(_done)
        job = self.store.get_job(job_id, include_result=False)
        lock_names = [f"{x['target_type']}:{x['target_key']}" for x in job.get("locks", [])]
        self.logger.info(
            "job #%s queued action=%s target=%s:%s locks=%s",
            job_id,
            spec.action,
            spec.target_type,
            spec.target_key,
            lock_names,
        )
        return job

    def get_job(self, job_id: int, include_result: bool = True) -> dict[str, Any]:
        return self.store.get_job(job_id, include_result=include_result)

    def get_job_logs(self, job_id: int, limit: int = 500) -> list[dict[str, Any]]:
        return self.store.get_job_logs(job_id, limit=limit)

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        return self.store.list_jobs(limit)

    def list_active_jobs(self) -> list[dict[str, Any]]:
        return self.store.list_active_jobs()

    def active_job(self, target_type: str, target_key: str | None = None) -> dict[str, Any] | None:
        return self.store.active_job(target_type, target_key)

    def check_locked(self, target_type: str, target_key: str) -> None:
        self.store.check_locked(target_type, target_key)

    def check_locks(self, locks: Iterable[LockTarget | tuple[str, str] | dict[str, str]]) -> None:
        normalized: list[tuple[str, str]] = []
        for item in locks:
            if isinstance(item, LockTarget):
                normalized.append((item.target_type, item.target_key))
            elif isinstance(item, dict):
                normalized.append((str(item["target_type"]), str(item["target_key"])))
            else:
                normalized.append((str(item[0]), str(item[1])))
        self.store.check_locks(normalized)

    def recover_jobs(self, keep_job_id: int | None = None) -> None:
        self.store.recover_jobs(keep_job_id=keep_job_id)

    def wait_for_job(self, job_id: int, timeout: float = 30.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.store.get_job(job_id, include_result=True)
            if job["status"] in ("success", "failed"):
                return job
            time.sleep(0.05)
        raise TimeoutError(f"Timed out waiting for job #{job_id}")

    def shutdown(self) -> None:
        try:
            self.executor.shutdown(wait=False, cancel_futures=True)
        except TypeError:  # pragma: no cover - older Python
            self.executor.shutdown(wait=False)
        self.logger.info("job executor shut down")


__all__ = ["JobService"]
