"""Fixtures for the backend test suite."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.infrastructure import orm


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
