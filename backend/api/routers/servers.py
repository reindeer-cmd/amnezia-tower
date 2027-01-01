"""Server, server history and raw server-user routes."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from ...application.servers import ServerUseCases
from ...domain.models import (
    JobEnvelope,
    RawUserClientRequest,
    RawUserCreateRequest,
    RawUserListEnvelope,
    RawUserRenameRequest,
    ServerCreate,
    ServerDetailEnvelope,
    ServerInstallRequest,
    ServerListEnvelope,
    ServerProvisionRequest,
    ServerUpdate,
)
from ..dependencies import get_server_use_cases

router = APIRouter(prefix="/api/servers", tags=["servers"])


@router.get("", response_model=ServerListEnvelope)
def list_servers(use_cases: ServerUseCases = Depends(get_server_use_cases)) -> dict:
    return {"servers": use_cases.list_servers()}


@router.post("", status_code=202, response_model=JobEnvelope)
def create_server(
    payload: ServerCreate,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_create(payload)}


@router.get("/{server_id}", response_model=ServerDetailEnvelope)
def server_detail(server_id: int, use_cases: ServerUseCases = Depends(get_server_use_cases)) -> dict:
    return {"detail": use_cases.detail(server_id)}


@router.patch("/{server_id}", status_code=202, response_model=JobEnvelope)
def update_server(
    server_id: int,
    payload: ServerUpdate,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_update(server_id, payload)}


@router.delete("/{server_id}", status_code=202, response_model=JobEnvelope)
def delete_server(server_id: int, use_cases: ServerUseCases = Depends(get_server_use_cases)) -> dict:
    return {"job": use_cases.submit_delete(server_id)}


@router.post("/{server_id}/probe", status_code=202, response_model=JobEnvelope)
def probe_server(server_id: int, use_cases: ServerUseCases = Depends(get_server_use_cases)) -> dict:
    return {"job": use_cases.submit_probe(server_id)}


@router.post("/{server_id}/install", status_code=202, response_model=JobEnvelope)
def install_server(
    server_id: int,
    payload: ServerInstallRequest | None = None,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_install(server_id, payload)}


@router.get("/{server_id}/history")
def server_history(
    server_id: int,
    range_key: str = Query("24h", alias="range"),
    use_cases: ServerUseCases = Depends(get_server_use_cases),
):
    return use_cases.history(server_id, range_key)


@router.post("/{server_id}/provision", status_code=202, response_model=JobEnvelope)
def provision_server(
    server_id: int,
    payload: ServerProvisionRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_provision(server_id, payload)}


@router.get("/{server_id}/users", response_model=RawUserListEnvelope)
def list_raw_users(
    server_id: int,
    protocol: Literal["awg", "xray"] = Query("awg"),
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"protocol": protocol, "users": use_cases.list_raw_users(server_id, protocol)}


@router.post("/{server_id}/users", status_code=202, response_model=JobEnvelope)
def create_raw_user(
    server_id: int,
    payload: RawUserCreateRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_raw_user_create(server_id, payload)}


@router.post("/{server_id}/users/config", status_code=202, response_model=JobEnvelope)
def raw_user_config(
    server_id: int,
    payload: RawUserClientRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_raw_user_config(server_id, payload)}


@router.post("/{server_id}/users/reset", status_code=202, response_model=JobEnvelope)
def raw_user_reset(
    server_id: int,
    payload: RawUserClientRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_raw_user_reset(server_id, payload)}


@router.post("/{server_id}/users/rename", status_code=202, response_model=JobEnvelope)
def raw_user_rename(
    server_id: int,
    payload: RawUserRenameRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_raw_user_rename(server_id, payload)}


@router.post("/{server_id}/users/delete", status_code=202, response_model=JobEnvelope)
def raw_user_delete(
    server_id: int,
    payload: RawUserClientRequest,
    use_cases: ServerUseCases = Depends(get_server_use_cases),
) -> dict:
    return {"job": use_cases.submit_raw_user_delete(server_id, payload)}
