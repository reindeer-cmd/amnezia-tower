"""Per-server service status, config and action routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...application.services import ServiceUseCases
from ...domain.models import (
    JobEnvelope,
    ServiceConfigUpdate,
    ServiceLogsEnvelope,
    ServicePresetConfigRequest,
    ServiceSavePresetRequest,
    ServersEnvelope,
)
from ..dependencies import get_service_use_cases

router = APIRouter(prefix="/api/servers/{server_id}/services", tags=["services"])


@router.get("")
def list_services(
    server_id: int,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
):
    return use_cases.list_services(server_id)


@router.get("/{service}", response_model=ServersEnvelope)
def get_service(
    server_id: int,
    service: str,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.get_service(server_id, service)


@router.patch("/{service}", response_model=ServersEnvelope)
def patch_service_config(
    server_id: int,
    service: str,
    payload: ServiceConfigUpdate,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.update_config(server_id, service, payload)


@router.post("/{service}", response_model=ServersEnvelope)
def post_service_config(
    server_id: int,
    service: str,
    payload: ServiceConfigUpdate,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.update_config(server_id, service, payload)


@router.post("/{service}/config/default", response_model=ServersEnvelope)
def update_service_default_config(
    server_id: int,
    service: str,
    payload: ServicePresetConfigRequest,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.update_default_config(server_id, service, payload)


@router.post("/{service}/config/save-preset", response_model=ServersEnvelope)
def save_service_config_preset(
    server_id: int,
    service: str,
    payload: ServiceSavePresetRequest,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.save_preset(server_id, service, payload)


@router.get("/{service}/logs", response_model=ServiceLogsEnvelope)
def service_logs(
    server_id: int,
    service: str,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return use_cases.get_logs(server_id, service)


@router.post("/{service}/{action}", status_code=202, response_model=JobEnvelope)
def service_action(
    server_id: int,
    service: str,
    action: str,
    use_cases: ServiceUseCases = Depends(get_service_use_cases),
) -> dict:
    return {"job": use_cases.submit_action(server_id, service, action)}
