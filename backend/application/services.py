"""Per-server service use cases."""
from __future__ import annotations

from typing import Any, Callable

from ..domain.errors import AppError
from ..domain.models import (
    JobSpec,
    LockTarget,
    ServiceConfigUpdate,
    ServicePresetConfigRequest,
    ServiceSavePresetRequest,
)
from ..infrastructure import services as ops
from ..infrastructure.jobs import JobContext
from .jobs import JobService

_SERVICE_ACTIONS = {
    "awg": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "logs"},
    "xray": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "logs"},
    "cloudflare": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "deploy", "test", "logs"},
    "dns": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "logs"},
    "telegram_mt": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "logs"},
    "telegram_web": {"install", "configure", "apply", "reinstall", "start", "stop", "restart", "logs"},
}


class ServiceUseCases:
    def __init__(self, db_path: str, jobs: JobService) -> None:
        self.db_path = db_path
        self.jobs = jobs

    def _locks(self, server_id: int, service: str) -> list[LockTarget]:
        return [
            LockTarget(target_type="server", target_key=str(server_id)),
            LockTarget(target_type="service", target_key=f"{server_id}:{service}"),
        ]

    def list_services(self, server_id: int) -> dict[str, Any]:
        return ops.get_server_services(self.db_path, int(server_id))

    def get_service(self, server_id: int, service: str) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        config = ops.get_server_service_config(self.db_path, int(server_id), service)
        services = ops.get_server_services(self.db_path, int(server_id))
        meta = ops._preset_mod.service_meta(self.db_path, int(server_id), service)
        return {
            "service": service,
            "config": config,
            **meta,
            "services": services,
        }

    def get_logs(self, server_id: int, service: str) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        return ops.service_logs(self.db_path, int(server_id), service)

    def update_config(
        self, server_id: int, service: str, payload: ServiceConfigUpdate
    ) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        locks = self._locks(server_id, service)
        self.jobs.check_locks(locks)
        data = payload.model_dump(exclude_unset=True)
        result = ops.update_server_service(self.db_path, int(server_id), service, data)
        meta = ops._preset_mod.service_meta(self.db_path, int(server_id), service)
        return {
            "service": service,
            "config": result,
            **meta,
            "services": ops.get_server_services(self.db_path, int(server_id)),
        }

    def update_default_config(
        self, server_id: int, service: str, payload: ServicePresetConfigRequest
    ) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        self.jobs.check_locks(self._locks(server_id, service))
        result = ops.update_default_config_from_service(
            self.db_path, int(server_id), service, payload.config
        )
        result["services"] = ops.get_server_services(self.db_path, int(server_id))
        return result

    def save_preset(
        self, server_id: int, service: str, payload: ServiceSavePresetRequest
    ) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        self.jobs.check_locks(self._locks(server_id, service))
        result = ops.save_preset_from_service(
            self.db_path, int(server_id), service, payload.name, payload.description, payload.config
        )
        result["services"] = ops.get_server_services(self.db_path, int(server_id))
        return result

    def submit_action(self, server_id: int, service: str, action: str) -> dict[str, Any]:
        if service not in ops.SERVICE_ORDER:
            raise AppError("Unknown service", 400)
        action = (action or "").strip().lower()
        if action not in _SERVICE_ACTIONS.get(service, set()):
            raise AppError(f"Unsupported action: {action}", 400)

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.log(f"Server #{server_id} service {service}: action {action}")
            ctx.update(10, f"Running {action} on {service}…")
            result = ops.service_action(self.db_path, int(server_id), service, action)
            ctx.log(f"Service {service} action {action} finished", level="success")
            ctx.update(95, "Finishing…")
            return result

        return self.jobs.submit(
            JobSpec(
                kind="service",
                action=action,
                target_type="service",
                target_key=f"{server_id}:{service}",
                locks=self._locks(server_id, service),
            ),
            runner,
        )


__all__ = ["ServiceUseCases"]
