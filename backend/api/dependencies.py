"""FastAPI dependency providers backed by the application DI container."""
from __future__ import annotations

from fastapi import Depends, Request

from ..application.activity import ActivityService
from ..application.cloudflare import CloudflareUseCases
from ..application.config_presets import ConfigPresetUseCases
from ..application.database import DatabaseUseCases
from ..application.jobs import JobService
from ..application.panel_users import PanelUserUseCases
from ..application.servers import ServerUseCases
from ..application.services import ServiceUseCases
from ..container import AppContainer
from ..infrastructure.config import Settings


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def get_settings(container: AppContainer = Depends(get_container)) -> Settings:
    return container.settings()


def get_job_service(container: AppContainer = Depends(get_container)) -> JobService:
    return container.job_service()


def get_activity_service(container: AppContainer = Depends(get_container)) -> ActivityService:
    return container.activity_service()


def get_server_use_cases(container: AppContainer = Depends(get_container)) -> ServerUseCases:
    return container.server_use_cases()


def get_service_use_cases(container: AppContainer = Depends(get_container)) -> ServiceUseCases:
    return container.service_use_cases()


def get_panel_user_use_cases(container: AppContainer = Depends(get_container)) -> PanelUserUseCases:
    return container.panel_user_use_cases()


def get_database_use_cases(container: AppContainer = Depends(get_container)) -> DatabaseUseCases:
    return container.database_use_cases()


def get_cloudflare_use_cases(container: AppContainer = Depends(get_container)) -> CloudflareUseCases:
    return container.cloudflare_use_cases()


def get_config_preset_use_cases(container: AppContainer = Depends(get_container)) -> ConfigPresetUseCases:
    return container.config_preset_use_cases()


__all__ = [
    "get_container",
    "get_settings",
    "get_job_service",
    "get_activity_service",
    "get_server_use_cases",
    "get_service_use_cases",
    "get_panel_user_use_cases",
    "get_database_use_cases",
    "get_cloudflare_use_cases",
    "get_config_preset_use_cases",
]
