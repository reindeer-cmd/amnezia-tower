"""Server use cases: compose infrastructure operations and background jobs."""
from __future__ import annotations

from typing import Any, Callable

from ..domain.errors import AppError
from ..domain.models import (
    JobSpec,
    LockTarget,
    RawUserClientRequest,
    RawUserCreateRequest,
    RawUserRenameRequest,
    ServerCreate,
    ServerInstallRequest,
    ServerProvisionRequest,
    ServerUpdate,
)
from ..infrastructure import servers as ops
from ..infrastructure import services as service_ops
from ..infrastructure import tracker as tracker_ops
from ..infrastructure.jobs import JobContext
from .jobs import JobService


class ServerUseCases:
    def __init__(self, db_path: str, jobs: JobService) -> None:
        self.db_path = db_path
        self.jobs = jobs

    def _submit(
        self,
        *,
        kind: str,
        action: str,
        target_type: str,
        target_key: str,
        locks: list[LockTarget],
        runner: Callable[[JobContext], Any],
    ) -> dict[str, Any]:
        return self.jobs.submit(
            JobSpec(
                kind=kind,
                action=action,
                target_type=target_type,
                target_key=target_key,
                locks=locks,
            ),
            runner,
        )

    # ------------------------------------------------------------------
    # Server CRUD / lifecycle
    # ------------------------------------------------------------------

    def list_servers(self) -> list[dict[str, Any]]:
        return ops.list_servers(self.db_path)

    def detail(self, server_id: int) -> dict[str, Any]:
        return ops.server_detail(self.db_path, server_id)

    def submit_create(self, payload: ServerCreate) -> dict[str, Any]:
        data = payload.model_dump()

        def runner(ctx: JobContext) -> dict[str, Any]:
            target = f"{data['ssh_user']}@{data['ssh_host']}:{data['ssh_port']}"
            auth = "local SSH key" if data.get("ssh_auth") == "key" else "password"
            ctx.log(f"Target {target} — authentication: {auth}")
            ctx.update(10, "Testing SSH connection and creating server…")
            result = ops.create_server(self.db_path, data)
            server = result.get("server") or {}
            probe = result.get("probe") or {}
            if server.get("id") is not None:
                ctx.log(f"Server saved with id #{server['id']}", level="success")
            if probe.get("ok") is False:
                ctx.log(f"Initial probe failed: {probe.get('error') or 'unknown error'}", level="warn")
            else:
                ctx.log("Initial probe completed successfully", level="success")
            ctx.update(90, "Server created and probed")
            return result

        return self._submit(
            kind="server",
            action="create-server",
            target_type="server",
            target_key="new",
            locks=[LockTarget(target_type="server", target_key="new")],
            runner=runner,
        )

    def submit_update(self, server_id: int, payload: ServerUpdate) -> dict[str, Any]:
        data = payload.model_dump(exclude_unset=True)

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(15, "Testing SSH connection and saving server…")
            server = ops.update_server(self.db_path, int(server_id), data)
            ctx.log(f"Server #{server_id} settings saved and connection verified", level="success")
            ctx.update(90, "Server updated")
            return {"server": server}

        return self._submit(
            kind="server",
            action="update-server",
            target_type="server",
            target_key=str(server_id),
            locks=[LockTarget(target_type="server", target_key=str(server_id))],
            runner=runner,
        )

    def submit_delete(self, server_id: int) -> dict[str, Any]:
        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(20, "Deleting server from panel…")
            ops.delete_server(self.db_path, int(server_id))
            ctx.log("Server removed from tower database (remote server untouched)", level="success")
            ctx.update(90, "Server deleted")
            return {"ok": True}

        return self._submit(
            kind="server",
            action="delete-server",
            target_type="server",
            target_key=str(server_id),
            locks=[LockTarget(target_type="server", target_key=str(server_id))],
            runner=runner,
        )

    def submit_probe(self, server_id: int) -> dict[str, Any]:
        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(15, "Probing server over SSH…")
            detail = ops.server_detail(self.db_path, int(server_id))
            ctx.log(
                f"Probe complete: AWG status={detail.get('status') or 'unknown'}, "
                f"xray={'ok' if (detail.get('xray') or {}).get('ok') else 'unavailable'}",
                level="success",
            )
            ctx.update(90, "Server probed")
            return {"detail": detail}

        return self._submit(
            kind="server",
            action="probe-server",
            target_type="server",
            target_key=str(server_id),
            locks=[LockTarget(target_type="server", target_key=str(server_id))],
            runner=runner,
        )

    def submit_install(self, server_id: int, payload: ServerInstallRequest | None = None) -> dict[str, Any]:
        req = payload or ServerInstallRequest()

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(10, "Installing AmneziaWG on server…")
            install = ops.install_server(
                self.db_path,
                int(server_id),
                port=req.port,
                subnet=req.subnet,
            )
            ctx.update(90, "Refreshing server detail…")
            return {"detail": ops.server_detail(self.db_path, int(server_id)), "install": install}

        return self._submit(
            kind="server",
            action="install-awg",
            target_type="server",
            target_key=str(server_id),
            locks=[LockTarget(target_type="server", target_key=str(server_id))],
            runner=runner,
        )

    def submit_provision(self, server_id: int, payload: ServerProvisionRequest) -> dict[str, Any]:
        svc_list = [str(x) for x in payload.services] if payload.services else None
        deploy = bool(payload.deploy_cloudflare)

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.log(
                "Provisioning services: " + ", ".join(svc_list or ["awg", "xray", "dns", "telegram_mt", "cloudflare"])
            )
            result = service_ops.provision_server(
                self.db_path,
                int(server_id),
                svc_list,
                deploy_cloudflare=deploy,
                progress=ctx.update,
            )
            for name, info in (result.get("results") or {}).items():
                if not isinstance(info, dict):
                    continue
                if info.get("ok"):
                    ctx.log(f"{name}: {info.get('message') or 'ok'}", level="success")
                elif info.get("skipped"):
                    ctx.log(f"{name}: skipped — {info.get('message') or 'not configured'}", level="warn")
                else:
                    ctx.log(f"{name}: failed — {info.get('error') or info.get('message') or 'unknown error'}", level="error")
            ctx.update(98, "Provisioning complete" if result.get("ok") else "Provisioning finished with issues")
            return result

        return self._submit(
            kind="server",
            action="provision",
            target_type="server",
            target_key=str(server_id),
            locks=[LockTarget(target_type="server", target_key=str(server_id))],
            runner=runner,
        )

    def history(self, server_id: int, range_key: str = "24h") -> dict[str, Any]:
        return tracker_ops.get_server_history(self.db_path, int(server_id), range_key)

    # ------------------------------------------------------------------
    # Raw server users
    # ------------------------------------------------------------------

    def list_raw_users(self, server_id: int, protocol: str = "awg") -> list[dict[str, Any]]:
        protocol = (protocol or "awg").lower()
        if protocol not in ("awg", "xray"):
            raise AppError("protocol must be awg or xray", 400)
        return ops.list_users(self.db_path, int(server_id), protocol)

    def _service_locks(self, server_id: int, protocol: str) -> list[LockTarget]:
        return [
            LockTarget(target_type="server", target_key=str(server_id)),
            LockTarget(target_type="service", target_key=f"{server_id}:{protocol}"),
        ]

    def submit_raw_user_create(self, server_id: int, payload: RawUserCreateRequest) -> dict[str, Any]:
        protocol = payload.protocol
        name = payload.name

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(15, f"Creating {protocol.upper()} user on server…")
            result = ops.create_user(self.db_path, int(server_id), name, protocol)
            ctx.update(90, "User created and config generated")
            return result

        return self._submit(
            kind="user",
            action="create-user",
            target_type="service",
            target_key=f"{server_id}:{protocol}",
            locks=self._service_locks(server_id, protocol),
            runner=runner,
        )

    def submit_raw_user_config(self, server_id: int, payload: RawUserClientRequest) -> dict[str, Any]:
        protocol = payload.protocol
        client_id = payload.client_id
        config_key = f"{server_id}:{protocol}:{client_id}"

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(25, "Generating config and QR codes…")
            result = ops.get_user_config(self.db_path, int(server_id), client_id, protocol)
            ctx.update(90, "Config ready")
            return result

        locks = self._service_locks(server_id, protocol) + [
            LockTarget(target_type="config", target_key=config_key)
        ]
        return self._submit(
            kind="config",
            action="user-config",
            target_type="config",
            target_key=config_key,
            locks=locks,
            runner=runner,
        )

    def submit_raw_user_reset(self, server_id: int, payload: RawUserClientRequest) -> dict[str, Any]:
        protocol = payload.protocol
        client_id = payload.client_id

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(15, f"Resetting {protocol.upper()} user keys/UUID…")
            result = ops.reset_user_config(self.db_path, int(server_id), client_id, protocol)
            ctx.update(90, "Keys reset and config generated")
            return result

        return self._submit(
            kind="user",
            action="reset-user",
            target_type="service",
            target_key=f"{server_id}:{protocol}",
            locks=self._service_locks(server_id, protocol),
            runner=runner,
        )

    def submit_raw_user_rename(self, server_id: int, payload: RawUserRenameRequest) -> dict[str, Any]:
        protocol = payload.protocol
        client_id = payload.client_id
        name = payload.name

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(20, "Renaming user…")
            result = ops.rename_user(self.db_path, int(server_id), client_id, name, protocol)
            ctx.update(90, "User renamed")
            return result

        return self._submit(
            kind="user",
            action="rename-user",
            target_type="service",
            target_key=f"{server_id}:{protocol}",
            locks=self._service_locks(server_id, protocol),
            runner=runner,
        )

    def submit_raw_user_delete(self, server_id: int, payload: RawUserClientRequest) -> dict[str, Any]:
        protocol = payload.protocol
        client_id = payload.client_id

        def runner(ctx: JobContext) -> dict[str, Any]:
            ctx.update(20, "Deleting user from server…")
            ops.delete_user(self.db_path, int(server_id), client_id, protocol)
            ctx.update(90, "User deleted")
            return {"ok": True}

        return self._submit(
            kind="user",
            action="delete-user",
            target_type="service",
            target_key=f"{server_id}:{protocol}",
            locks=self._service_locks(server_id, protocol),
            runner=runner,
        )


__all__ = ["ServerUseCases"]
