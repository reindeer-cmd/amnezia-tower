"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ..container import AppContainer, build_container
from ..domain.constants import TOWER_APP_ID, TOWER_SCHEMA_VERSION
from ..infrastructure import activity as activity_ops
from ..infrastructure.config import Settings
from ..infrastructure.logging import configure_logging
from .errors import register_exception_handlers
from .middleware import BasicAuthMiddleware, RequestLoggingMiddleware
from .routers import (
    activity as activity_router,
    cloudflare as cloudflare_router,
    config_presets as config_presets_router,
    database as database_router,
    health as health_router,
    jobs as jobs_router,
    servers as servers_router,
    services as services_router,
    users as users_router,
)

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
APP_VERSION = "2.0.0"


def create_app(settings: Settings | None = None, *, start_workers: bool = True) -> FastAPI:
    runtime_settings = settings or Settings()
    configure_logging(runtime_settings)
    logger = logging.getLogger("amnezia.app")
    activity_ops.init_db(runtime_settings.dashboard_db)
    container: AppContainer = build_container(runtime_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        jobs = container.job_service()
        jobs.recover_jobs()
        logger.info(
            "Amnezia Tower starting app=%s schema=v%s db_backend=%s db=%s log_file=%s workers=%s",
            TOWER_APP_ID,
            TOWER_SCHEMA_VERSION,
            runtime_settings.database_backend,
            runtime_settings.resolved_database_location,
            runtime_settings.resolved_log_file,
            "on" if start_workers else "off",
        )
        if start_workers:
            container.worker_manager().start()
        try:
            yield
        finally:
            if start_workers:
                container.worker_manager().stop()
            jobs.shutdown()
            logger.info("Amnezia Tower stopped")

    app = FastAPI(
        title="Amnezia Tower",
        version=APP_VERSION,
        description="Local Docker management panel for remote self-hosted Amnezia servers",
        lifespan=lifespan,
    )
    app.state.container = container
    app.state.settings = runtime_settings
    app.state.start_workers = start_workers

    register_exception_handlers(app)
    # Middleware added last is outermost: logging wraps auth so 401s are logged.
    app.add_middleware(BasicAuthMiddleware, settings=runtime_settings)
    app.add_middleware(RequestLoggingMiddleware)

    app.include_router(health_router.router)
    app.include_router(activity_router.router)
    app.include_router(jobs_router.router)
    app.include_router(servers_router.router)
    app.include_router(services_router.router)
    app.include_router(users_router.router)
    app.include_router(database_router.router)
    app.include_router(cloudflare_router.router)
    app.include_router(config_presets_router.router)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR), check_dir=False), name="static")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if (
            full_path.startswith(("api/", "static/"))
            or full_path in ("healthz", "metrics", "openapi.json", "docs", "redoc")
            or full_path.startswith("docs/")
        ):
            raise HTTPException(status_code=404, detail="not found")
        index = STATIC_DIR / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=503, detail="Frontend assets are not built")
        return FileResponse(index, media_type="text/html; charset=utf-8")

    return app


__all__ = ["create_app", "APP_VERSION"]
