"""Tower database use cases: metadata, export and locked import jobs."""
from __future__ import annotations

from typing import Any

from ..domain.errors import AppError
from ..domain.models import JobSpec, LockTarget
from ..infrastructure import database as ops
from ..infrastructure.jobs import JobContext
from .jobs import JobService

_DATABASE_LOCK = LockTarget(target_type="database", target_key="tower")


class DatabaseUseCases:
    def __init__(self, db_path: str, jobs: JobService) -> None:
        self.db_path = db_path
        self.jobs = jobs

    def info(self) -> dict[str, Any]:
        return ops.tower_info(self.db_path)

    def export(self) -> tuple[bytes, str, int]:
        self.jobs.check_locks([_DATABASE_LOCK])
        return ops.export_tower_db(self.db_path)

    def submit_import(self, raw: bytes) -> dict[str, Any]:
        self.jobs.check_locks([_DATABASE_LOCK])
        active = self.jobs.list_active_jobs()
        if active:
            raise AppError(
                f"Wait for active job #{active[0]['id']} to finish before importing the database",
                409,
            )
        candidate = ops.save_import_candidate(raw)

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.log("Validated candidate snapshot; preparing database swap")
            ctx.update(20, "Applying validated tower database…")
            snapshot = self.jobs.get_job(ctx.job_id, include_result=False)
            logs = self.jobs.get_job_logs(ctx.job_id)
            try:
                ops.inject_import_job(candidate, snapshot, logs=logs)
                ctx.log("Replacing active tower database contents…")
                result = ops.import_tower_db(candidate, self.db_path)
                # Mark stale in-flight rows from the imported snapshot as failed,
                # but keep the active import job (and its lock) visible.
                self.jobs.recover_jobs(keep_job_id=ctx.job_id)
                ctx.log(
                    "Imported schema version "
                    f"{result.get('imported_schema_version')} (database version "
                    f"{result.get('schema_version')})",
                    level="success",
                )
                ctx.update(92, "Database imported; reloading panel state…")
                return result
            finally:
                ops.cleanup_import_candidate(candidate)

        try:
            return self.jobs.submit(
                JobSpec(
                    kind="database",
                    action="import-db",
                    target_type="database",
                    target_key="tower",
                    locks=[_DATABASE_LOCK],
                    exclusive=True,
                ),
                runner,
            )
        except Exception:
            ops.cleanup_import_candidate(candidate)
            raise


__all__ = ["DatabaseUseCases"]
