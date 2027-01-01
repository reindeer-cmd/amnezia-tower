"""Unified panel-user routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...application.panel_users import PanelUserUseCases
from ...domain.models import (
    EntityJobEnvelope,
    JobEnvelope,
    PanelUserConfigRequest,
    PanelUserCreate,
    PanelUserEnvelope,
    PanelUserListEnvelope,
    PanelUserUpdate,
)
from ..dependencies import get_panel_user_use_cases

router = APIRouter(prefix="/api/users", tags=["panel users"])


@router.get("", response_model=PanelUserListEnvelope)
def list_users(use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases)) -> dict:
    return {"users": use_cases.list_users()}


@router.post("", status_code=202, response_model=EntityJobEnvelope)
def create_user(
    payload: PanelUserCreate,
    use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases),
) -> dict:
    return use_cases.create_user(payload)


@router.get("/{user_id}", response_model=PanelUserEnvelope)
def get_user(user_id: int, use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases)) -> dict:
    return {"user": use_cases.get_user(user_id)}


@router.patch("/{user_id}", status_code=202, response_model=EntityJobEnvelope)
def patch_user(
    user_id: int,
    payload: PanelUserUpdate,
    use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases),
) -> dict:
    return use_cases.update_user(user_id, payload)


@router.post("/{user_id}", status_code=202, response_model=EntityJobEnvelope, include_in_schema=False)
def post_user(
    user_id: int,
    payload: PanelUserUpdate,
    use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases),
) -> dict:
    return use_cases.update_user(user_id, payload)


@router.delete("/{user_id}", status_code=202, response_model=JobEnvelope)
def delete_user(user_id: int, use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases)) -> dict:
    return use_cases.delete_user(user_id)


@router.post("/{user_id}/config", status_code=202, response_model=JobEnvelope)
def user_config(
    user_id: int,
    payload: PanelUserConfigRequest,
    use_cases: PanelUserUseCases = Depends(get_panel_user_use_cases),
) -> dict:
    return {"job": use_cases.submit_config_job(user_id, payload)}
