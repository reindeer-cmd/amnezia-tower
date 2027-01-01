"""Global service config preset routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...application.config_presets import ConfigPresetUseCases
from ...domain.models import (
    ConfigPresetCreate,
    ConfigPresetEnvelope,
    ConfigPresetListEnvelope,
    ConfigPresetUpdate,
)
from ..dependencies import get_config_preset_use_cases

router = APIRouter(prefix="/api/config-presets", tags=["config presets"])


@router.get("", response_model=ConfigPresetListEnvelope)
def list_presets(
    service: str | None = Query(None),
    use_cases: ConfigPresetUseCases = Depends(get_config_preset_use_cases),
) -> dict:
    return {"presets": use_cases.list(service)}


@router.post("", response_model=ConfigPresetEnvelope)
def create_preset(
    payload: ConfigPresetCreate,
    use_cases: ConfigPresetUseCases = Depends(get_config_preset_use_cases),
) -> dict:
    return {"preset": use_cases.create(payload)}


@router.patch("/{preset_id}", response_model=ConfigPresetEnvelope)
def update_preset(
    preset_id: int,
    payload: ConfigPresetUpdate,
    use_cases: ConfigPresetUseCases = Depends(get_config_preset_use_cases),
) -> dict:
    return {"preset": use_cases.update(preset_id, payload)}


@router.delete("/{preset_id}")
def delete_preset(
    preset_id: int,
    use_cases: ConfigPresetUseCases = Depends(get_config_preset_use_cases),
) -> dict:
    return use_cases.delete(preset_id)


@router.post("/{preset_id}/default", response_model=ConfigPresetEnvelope)
def set_default_preset(
    preset_id: int,
    use_cases: ConfigPresetUseCases = Depends(get_config_preset_use_cases),
) -> dict:
    return {"preset": use_cases.set_default(preset_id)}
