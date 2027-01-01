"""Shared fixtures and helpers for the backend test suite."""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.infrastructure import orm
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
    return create_app(settings=settings, start_workers=False)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def tower_db(tmp_path: Path) -> str:
    path = str(tmp_path / "tower.db")
    orm.initialize_database(path)
    return path


def create_server(db_path: str, name: str = "Test Server") -> int:
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        row = orm.Server(
            name=name,
            ssh_host="203.0.113.10",
            ssh_port=22,
            ssh_user="root",
            ssh_password="secret",
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return int(row.id)


def wait_for_job(client: TestClient, job_id: int, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()["job"]
        if job["status"] in ("success", "failed"):
            return job
        time.sleep(0.03)
    raise AssertionError(f"job #{job_id} did not finish")
