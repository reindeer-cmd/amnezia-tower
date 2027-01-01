"""Shared pytest fixtures for hermetic FastAPI tests."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.infrastructure.config import Settings


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        dashboard_db=str(tmp_path / "tower.db"),
        log_dir=str(tmp_path / "logs"),
        log_level="INFO",
        dashboard_password="",
        clients_file=str(tmp_path / "clients.json"),
    )


@pytest.fixture()
def app(settings: Settings):
    application = create_app(settings=settings, start_workers=False)
    return application


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def wait_for_job(client: TestClient, job_id: int, timeout: float = 5.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()["job"]
        if job["status"] in ("success", "failed"):
            return job
        time.sleep(0.03)
    raise AssertionError(f"job #{job_id} did not finish")
