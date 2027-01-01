"""Application dependency-injection container (dependency-injector)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from dependency_injector import containers, providers

from .application.activity import ActivityService
from .application.cloudflare import CloudflareUseCases
from .application.config_presets import ConfigPresetUseCases
from .application.database import DatabaseUseCases
from .application.jobs import JobService
from .application.panel_users import PanelUserUseCases
from .application.servers import ServerUseCases
from .application.services import ServiceUseCases
from .application.workers import WorkerManager
from .infrastructure.config import Settings
from .infrastructure.jobs import JobStore


class AppContainer(containers.DeclarativeContainer):
    """Wires application services to infrastructure adapters."""

    settings = providers.Object(None)

    job_store = providers.Singleton(
        lambda s: JobStore(s.dashboard_db),
        settings,
    )
    job_executor = providers.Singleton(
        lambda s: ThreadPoolExecutor(
            max_workers=s.job_workers,
            thread_name_prefix="amnezia-job",
        ),
        settings,
    )
    job_service = providers.Singleton(
        JobService,
        store=job_store,
        executor=job_executor,
    )

    activity_service = providers.Singleton(ActivityService, settings=settings)

    server_use_cases = providers.Singleton(
        lambda s, jobs: ServerUseCases(s.dashboard_db, jobs),
        settings,
        job_service,
    )
    service_use_cases = providers.Singleton(
        lambda s, jobs: ServiceUseCases(s.dashboard_db, jobs),
        settings,
        job_service,
    )
    panel_user_use_cases = providers.Singleton(
        lambda s, jobs: PanelUserUseCases(s.dashboard_db, jobs),
        settings,
        job_service,
    )
    database_use_cases = providers.Singleton(
        lambda s, jobs: DatabaseUseCases(s.dashboard_db, jobs),
        settings,
        job_service,
    )
    cloudflare_use_cases = providers.Singleton(
        lambda s, jobs: CloudflareUseCases(s.dashboard_db, jobs),
        settings,
        job_service,
    )
    config_preset_use_cases = providers.Singleton(
        lambda s: ConfigPresetUseCases(s.dashboard_db),
        settings,
    )

    worker_manager = providers.Singleton(
        WorkerManager,
        settings=settings,
        activity_service=activity_service,
        user_service=panel_user_use_cases,
    )


def build_container(settings: Settings) -> AppContainer:
    return AppContainer(settings=settings)


__all__ = ["AppContainer", "build_container"]
