"""Cloudflare settings and Worker deployment use cases."""
from __future__ import annotations

from typing import Any

from ..domain.errors import AppError
from ..domain.models import (
    CloudflareConfigUpdate,
    CloudflareDeployRequest,
    JobSpec,
    LockTarget,
)
from ..infrastructure import cloudflare as ops
from ..infrastructure.jobs import JobContext
from .jobs import JobService


class CloudflareUseCases:
    def __init__(self, db_path: str, jobs: JobService) -> None:
        self.db_path = db_path
        self.jobs = jobs

    def get_global(self) -> dict[str, Any]:
        return ops.get_cloudflare(self.db_path)

    def update_global(self, payload: CloudflareConfigUpdate) -> dict[str, Any]:
        data = payload.model_dump(exclude_unset=True)
        return ops.update_cloudflare(self.db_path, data)

    def _resolve_server_id(self, server_id: int | None) -> int:
        if server_id is not None:
            return int(server_id)
        row = ops._first_server_row(self.db_path)
        if row is None:
            raise AppError("Add a server before deploying the Cloudflare Worker", 404)
        return int(row["id"])

    def submit_deploy(self, payload: CloudflareDeployRequest | None = None) -> dict[str, Any]:
        sid = self._resolve_server_id(payload.server_id if payload else None)
        locks = [
            LockTarget(target_type="server", target_key=str(sid)),
            LockTarget(target_type="service", target_key=f"{sid}:cloudflare"),
        ]

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(15, "Syncing Cloudflare origin and deploying Worker…")
            result = ops.cloudflare_deploy(self.db_path, sid)
            ctx.update(90, "Cloudflare Worker deployed")
            return result

        return self.jobs.submit(
            JobSpec(
                kind="service",
                action="deploy-cloudflare",
                target_type="service",
                target_key=f"{sid}:cloudflare",
                locks=locks,
            ),
            runner,
        )

    def submit_test(self, payload: CloudflareDeployRequest | None = None) -> dict[str, Any]:
        server_id = payload.server_id if payload else None
        if server_id is None:
            locks = [LockTarget(target_type="cloudflare", target_key="global")]
            target_type, target_key = "cloudflare", "global"
        else:
            sid = int(server_id)
            locks = [
                LockTarget(target_type="server", target_key=str(sid)),
                LockTarget(target_type="service", target_key=f"{sid}:cloudflare"),
            ]
            target_type, target_key = "service", f"{sid}:cloudflare"

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(20, "Testing Cloudflare Worker health…")
            result = ops.cloudflare_test(
                self.db_path,
                int(server_id) if server_id is not None else None,
            )
            ctx.update(90, "Cloudflare Worker tested")
            return result

        return self.jobs.submit(
            JobSpec(
                kind="service",
                action="test-cloudflare",
                target_type=target_type,
                target_key=target_key,
                locks=locks,
            ),
            runner,
        )


__all__ = ["CloudflareUseCases"]
