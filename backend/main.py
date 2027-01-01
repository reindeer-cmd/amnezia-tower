"""Uvicorn entrypoint for the Amnezia Tower FastAPI application."""
from __future__ import annotations

import uvicorn

from .api.app import create_app
from .infrastructure.config import Settings


def main() -> None:
    settings = Settings()
    app = create_app(settings=settings)
    uvicorn.run(
        app,
        host=settings.dashboard_host,
        port=settings.dashboard_port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
