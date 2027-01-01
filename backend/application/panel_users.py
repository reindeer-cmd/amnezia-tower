"""Unified panel-user use cases with locked sync/config jobs."""
from __future__ import annotations

import logging
from typing import Any, Callable

from ..domain.errors import AppError
from ..domain.models import (
    JobSpec,
    LockTarget,
    PanelUserConfigRequest,
    PanelUserCreate,
    PanelUserUpdate,
)
from ..infrastructure import panel_users as ops
from ..infrastructure.jobs import JobContext
from .jobs import JobService

_ALIASES = {
    "telegram": "telegram_mt",
    "mtproxy": "telegram_mt",
    "telegram_web_proxy": "telegram_web",
    "tproxy": "telegram_web",
}
_REMOTE_SERVICES = {"awg", "xray"}


def _canonical_service(value: Any) -> str:
    svc = str(value or "").strip().lower()
    return _ALIASES.get(svc, svc)


class PanelUserUseCases:
    def __init__(self, db_path: str, jobs: JobService) -> None:
        self.db_path = db_path
        self.jobs = jobs
        self.logger = logging.getLogger("amnezia.panel_users")

    def list_users(self) -> list[dict[str, Any]]:
        return ops.list_panel_users(self.db_path)

    def get_user(self, user_id: int) -> dict[str, Any]:
        return ops.get_panel_user(self.db_path, int(user_id))

    # ------------------------------------------------------------------
    # Lock helpers
    # ------------------------------------------------------------------

    def _sync_locks(self, user_id: int, user: dict[str, Any]) -> list[LockTarget]:
        locks = [LockTarget(target_type="user", target_key=str(user_id))]
        for assignment in user.get("assignments") or []:
            sid = assignment.get("server_id")
            svc = _canonical_service(assignment.get("service"))
            if sid is None or svc not in _REMOTE_SERVICES:
                continue
            locks.append(LockTarget(target_type="server", target_key=str(sid)))
            locks.append(LockTarget(target_type="service", target_key=f"{sid}:{svc}"))
        return locks

    def _locks_from_raw_assignments(self, assignments: Any) -> list[LockTarget]:
        locks: list[LockTarget] = []
        if not isinstance(assignments, list):
            return locks
        for item in assignments:
            if not isinstance(item, dict):
                continue
            sid = item.get("server_id")
            if sid in (None, ""):
                continue
            services = item.get("services")
            if not isinstance(services, list):
                services = [item.get("service")] if item.get("service") else []
            for svc in services:
                name = _canonical_service(svc)
                if name not in _REMOTE_SERVICES:
                    continue
                locks.append(LockTarget(target_type="server", target_key=str(sid)))
                locks.append(LockTarget(target_type="service", target_key=f"{sid}:{name}"))
        return locks

    def _submit_sync(self, user_id: int, action: str, locks: list[LockTarget]) -> dict[str, Any]:
        runner = ops.make_sync_job_runner(self.db_path, int(user_id), action)
        return self.jobs.submit(
            JobSpec(
                kind="user",
                action=action,
                target_type="user",
                target_key=str(user_id),
                locks=locks,
            ),
            runner,
        )

    # ------------------------------------------------------------------
    # CRUD / sync
    # ------------------------------------------------------------------

    def create_user(self, payload: PanelUserCreate) -> dict[str, Any]:
        data = payload.model_dump()
        pre_locks = self._locks_from_raw_assignments(data.get("assignments"))
        if pre_locks:
            self.jobs.check_locks(pre_locks)
        result = ops.create_panel_user(self.db_path, data, submit_job=False)
        user = result["user"]
        uid = int(user["id"])
        locks = self._sync_locks(uid, user)
        try:
            job = self._submit_sync(uid, "create", locks)
        except Exception:
            ops.remove_panel_user_record(self.db_path, uid)
            raise
        return {"user": ops.get_panel_user(self.db_path, uid), "job": job}

    def update_user(self, user_id: int, payload: PanelUserUpdate) -> dict[str, Any]:
        uid = int(user_id)
        existing = ops.get_panel_user(self.db_path, uid)
        data = payload.model_dump(exclude_unset=True)
        pre_locks = self._sync_locks(uid, existing)
        if "assignments" in data:
            pre_locks.extend(self._locks_from_raw_assignments(data.get("assignments") or []))
        self.jobs.check_locks(pre_locks)
        result = ops.update_panel_user(self.db_path, uid, data, submit_job=False)
        user = result["user"]
        locks = self._sync_locks(uid, user)
        job = self._submit_sync(uid, "update", locks)
        return {"user": ops.get_panel_user(self.db_path, uid), "job": job}

    def delete_user(self, user_id: int) -> dict[str, Any]:
        uid = int(user_id)
        user = ops.get_panel_user(self.db_path, uid)
        locks = self._sync_locks(uid, user)
        job = self._submit_sync(uid, "delete", locks)
        return {"job": job}

    # ------------------------------------------------------------------
    # Config generation
    # ------------------------------------------------------------------

    def submit_config_job(self, user_id: int, payload: PanelUserConfigRequest) -> dict[str, Any]:
        uid = int(user_id)
        service = _canonical_service(payload.service)
        if service not in ops.PANEL_SERVICES:
            raise AppError("Unknown service", 400)
        sid = int(payload.server_id)
        key = f"{sid}:{service}:{uid}"
        runner = ops.make_config_job_runner(self.db_path, uid, sid, service)

        def wrapped(ctx: JobContext) -> Any:
            return runner(ctx)

        return self.jobs.submit(
            JobSpec(
                kind="config",
                action="config",
                target_type="config",
                target_key=key,
                locks=[LockTarget(target_type="config", target_key=key)],
            ),
            wrapped,
        )

    # ------------------------------------------------------------------
    # Quota reconciliation (called by WorkerManager)
    # ------------------------------------------------------------------

    def reconcile(self) -> None:
        users = ops.list_panel_users(self.db_path)
        for user in users:
            uid = int(user["id"])
            if self.jobs.active_job("user", str(uid)):
                continue
            assignments = user.get("assignments") or []
            if not assignments:
                continue
            should_active = not user.get("blocked_reason")
            needs = any(bool(a.get("active")) != should_active for a in assignments)
            if not needs:
                continue
            locks = self._sync_locks(uid, user)
            try:
                self._submit_sync(uid, "enforce", locks)
            except AppError as exc:
                if exc.status != 409:
                    self.logger.warning("could not start enforce job for user %s: %s", uid, exc.message)
                else:
                    self.logger.debug("user %s reconciliation skipped: %s", uid, exc.message)


__all__ = ["PanelUserUseCases"]
