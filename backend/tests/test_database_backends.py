"""Database backend selection, Alembic migrations and PostgreSQL round-trips."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import BigInteger, MetaData, Table, create_engine, inspect, select as sa_select
from sqlmodel import Session, SQLModel, select

from backend.domain import constants as tower_constants
from backend.domain.errors import AppError
from backend.infrastructure import database as db_ops
from backend.infrastructure import migrations as migration_ops
from backend.infrastructure import orm
from backend.infrastructure.config import Settings

POSTGRES_TEST_URL = os.getenv("TOWER_TEST_POSTGRES_URL", "")


def test_settings_default_sqlite_backend(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, dashboard_db=str(tmp_path / "tower.db"))
    assert settings.dashboard_db_backend == "sqlite"
    assert settings.database_backend == "sqlite"
    assert settings.dashboard_db == str(tmp_path / "tower.db")


def test_settings_postgres_flag_builds_encoded_url() -> None:
    settings = Settings(
        _env_file=None,
        dashboard_db_backend="postgres",
        postgres_host="db.example",
        postgres_port=5433,
        postgres_db="amnezia_tower",
        postgres_user="tower",
        postgres_password="p@ss word",
    )
    assert settings.dashboard_db == "postgresql+psycopg://tower:p%40ss%20word@db.example:5433/amnezia_tower"
    assert settings.database_backend == "postgres"
    location = settings.resolved_database_location
    assert location == "postgresql+psycopg://tower:***@db.example:5433/amnezia_tower"
    assert "p@ss" not in location


def test_settings_reads_backend_flag_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DASHBOARD_DB_BACKEND", "postgresql")
    monkeypatch.setenv("POSTGRES_HOST", "postgres")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("POSTGRES_DB", "tower")
    monkeypatch.setenv("POSTGRES_USER", "u")
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret")
    monkeypatch.delenv("DASHBOARD_DATABASE_URL", raising=False)
    monkeypatch.delenv("DASHBOARD_DB", raising=False)
    settings = Settings(_env_file=None, log_dir=str(tmp_path / "logs"))
    assert settings.database_backend == "postgres"
    assert settings.dashboard_db == "postgresql+psycopg://u:secret@postgres:5432/tower"


def test_settings_database_url_override(monkeypatch) -> None:
    monkeypatch.setenv(
        "DASHBOARD_DATABASE_URL",
        "postgresql+psycopg://user:pass@db.internal:5432/custom",
    )
    monkeypatch.setenv("DASHBOARD_DB_BACKEND", "sqlite")
    settings = Settings(_env_file=None)
    assert settings.dashboard_db == "postgresql+psycopg://user:pass@db.internal:5432/custom"
    assert settings.database_backend == "postgres"


def test_settings_rejects_unknown_backend(monkeypatch) -> None:
    monkeypatch.setenv("DASHBOARD_DB_BACKEND", "mysql")
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)
    assert "DASHBOARD_DB_BACKEND must be 'sqlite' or 'postgres'" in str(exc_info.value)


def test_database_location_masks_postgres_password() -> None:
    backend, filename, location = db_ops._database_location(
        "postgresql+psycopg://user:topsecret@db.example:5432/amnezia_tower"
    )
    assert backend == "postgres"
    assert filename == "amnezia_tower"
    assert "topsecret" not in location
    assert location == "postgresql+psycopg://user:***@db.example:5432/amnezia_tower"


def test_fresh_sqlite_runs_alembic_migrations_and_is_idempotent(tmp_path: Path) -> None:
    path = str(tmp_path / "fresh.db")
    orm.initialize_database(path)
    engine = orm.get_engine(path)
    tables = set(inspect(engine).get_table_names())
    assert "alembic_version" in tables
    assert {"servers", "jobs", "job_locks", "job_logs", "tower_meta"}.issubset(tables)

    version_table = Table("alembic_version", MetaData(), autoload_with=engine)
    with engine.connect() as conn:
        heads = list(conn.execute(sa_select(version_table.c.version_num)).scalars())
    expected_head = ScriptDirectory.from_config(migration_ops.alembic_config(path)).get_current_head()
    assert heads == [expected_head]

    now = int(time.time())
    with orm.session_scope(path) as session:
        session.add(orm.Server(
            name="Keep Me", ssh_host="203.0.113.10", ssh_port=22, ssh_user="root",
            ssh_password="secret", created_at=now, updated_at=now,
        ))
        session.commit()

    # Running initialization again must not re-run create_table or lose data.
    orm.initialize_database(path)
    with orm.session_scope(path) as session:
        names = [row.name for row in session.exec(select(orm.Server)).all()]
    assert names == ["Keep Me"]
    assert db_ops.tower_info(path)["backend"] == "sqlite"


def test_legacy_sqlite_database_is_adopted_and_stamped(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    legacy_engine = create_engine(f"sqlite:///{path}", future=True)
    SQLModel.metadata.create_all(legacy_engine)
    now = int(time.time())
    with Session(legacy_engine) as session:
        session.add(orm.TowerMeta(key="app_id", value=tower_constants.TOWER_APP_ID))
        session.add(orm.TowerMeta(key="schema_version", value=str(tower_constants.TOWER_SCHEMA_VERSION)))
        session.add(orm.Server(
            name="Legacy Server", ssh_host="203.0.113.20", ssh_port=22, ssh_user="root",
            ssh_password="secret", created_at=now, updated_at=now,
        ))
        session.commit()
    legacy_engine.dispose()

    orm.initialize_database(str(path))
    engine = orm.get_engine(str(path))
    assert "alembic_version" in set(inspect(engine).get_table_names())
    with orm.session_scope(str(path)) as session:
        names = [row.name for row in session.exec(select(orm.Server)).all()]
    assert names == ["Legacy Server"]


def test_legacy_foreign_database_is_rejected_before_stamping(tmp_path: Path) -> None:
    path = tmp_path / "foreign.db"
    legacy_engine = create_engine(f"sqlite:///{path}", future=True)
    SQLModel.metadata.create_all(legacy_engine)
    with Session(legacy_engine) as session:
        session.add(orm.TowerMeta(key="app_id", value="some-other-app"))
        session.commit()
    legacy_engine.dispose()

    with pytest.raises(AppError) as exc_info:
        orm.initialize_database(str(path))
    assert exc_info.value.status == 409
    assert "alembic_version" not in set(inspect(orm.get_engine(str(path))).get_table_names())


def _reset_postgres(db_url: str) -> None:
    engine = orm.get_engine(db_url)
    SQLModel.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    orm.dispose_engine(db_url)


@pytest.mark.skipif(not POSTGRES_TEST_URL, reason="set TOWER_TEST_POSTGRES_URL to a throwaway PostgreSQL database")
def test_postgres_migrations_roundtrip_and_sequences() -> None:
    db_url = POSTGRES_TEST_URL
    orm.dispose_engine(db_url)
    _reset_postgres(db_url)
    try:
        orm.initialize_database(db_url)
        info = db_ops.tower_info(db_url)
        assert info["backend"] == "postgres"
        assert info["schema_version"] == tower_constants.TOWER_SCHEMA_VERSION
        assert info["compatible"] is True
        history_cols = {
            col["name"]: col["type"]
            for col in inspect(orm.get_engine(db_url)).get_columns("server_history")
        }
        assert isinstance(history_cols["disk_total"], BigInteger)
        assert isinstance(history_cols["mem_total"], BigInteger)
        assert isinstance(history_cols["net_rx"], BigInteger)
        insp = inspect(orm.get_engine(db_url))
        assert "config_presets" in insp.get_table_names()
        service_cols = {col["name"] for col in insp.get_columns("server_services")}
        assert {"config_mode", "preset_id"} <= service_cols

        now = int(time.time())
        with orm.session_scope(db_url) as session:
            session.add(orm.Server(
                name="Postgres Snapshot", ssh_host="203.0.113.30", ssh_port=22,
                ssh_user="root", ssh_password="secret", created_at=now, updated_at=now,
            ))
            session.commit()
            first_id = int(session.exec(select(orm.Server)).one().id)  # type: ignore[arg-type]

        data, filename, version = db_ops.export_tower_db(db_url)
        assert filename.startswith("amnezia-tower-v")
        assert version == tower_constants.TOWER_SCHEMA_VERSION
        candidate = db_ops.save_import_candidate(data)
        assert db_ops.validate_tower_db(candidate)["schema_version"] == version

        with orm.session_scope(db_url) as session:
            session.add(orm.Server(
                name="Will Be Replaced", ssh_host="203.0.113.31", ssh_port=22,
                ssh_user="root", ssh_password="secret", created_at=now, updated_at=now,
            ))
            session.commit()

        try:
            result = db_ops.import_tower_db(candidate, db_url)
        finally:
            db_ops.cleanup_import_candidate(candidate)
        assert result["ok"] is True
        assert result["schema_version"] == version
        with orm.session_scope(db_url) as session:
            names = [row.name for row in session.exec(select(orm.Server)).all()]
        assert names == ["Postgres Snapshot"]

        # Explicit-id import must leave SERIAL sequences usable for new rows.
        with orm.session_scope(db_url) as session:
            row = orm.Server(
                name="After Import", ssh_host="203.0.113.32", ssh_port=22,
                ssh_user="root", ssh_password="secret", created_at=now, updated_at=now,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            assert row.id is not None and int(row.id) > first_id
    finally:
        _reset_postgres(db_url)
