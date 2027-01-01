"""Alembic migration runner shared by app startup and the Alembic CLI.

New databases are created by ``alembic upgrade head``. Existing databases from
pre-Alembic Tower releases (which have ``tower_meta`` but no
``alembic_version``) are adopted once: missing tables/columns are created
idempotently, then the database is stamped at the current head.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel

from ..domain.constants import TOWER_APP_ID
from ..domain.errors import AppError
from . import orm

_LOG = logging.getLogger("amnezia.migrations")
_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _ROOT / "alembic.ini"
_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def alembic_config(db_key: str) -> Config:
    """Build an Alembic config bound to the same engine used by the app."""
    config = Config(str(_ALEMBIC_INI))
    config.set_main_option("script_location", str(_MIGRATIONS_DIR))
    config.attributes["database_url"] = orm.sqlalchemy_url(db_key)
    config.attributes["engine"] = orm.get_engine(db_key)
    config.attributes["skip_logging"] = True
    return config


def _wait_for_database(engine, attempts: int = 30, delay: float = 1.0) -> None:  # type: ignore[no-untyped-def]
    if engine.dialect.name == "sqlite":
        return
    last_error: OperationalError | None = None
    for attempt in range(attempts):
        try:
            with engine.connect():
                return
        except OperationalError as exc:
            last_error = exc
            if attempt + 1 < attempts:
                first_line = str(exc).splitlines()[0][:200]
                _LOG.warning(
                    "database not ready (attempt %s/%s): %s",
                    attempt + 1,
                    attempts,
                    first_line,
                )
                time.sleep(delay)
    if last_error is not None:
        raise last_error
    raise RuntimeError("database is unavailable")


def _adopt_legacy_database(db_key: str, engine) -> None:  # type: ignore[no-untyped-def]
    """Bring a pre-Alembic Tower SQLite/Postgres DB to the current schema."""
    with orm.session_scope(db_key) as session:
        marker = session.get(orm.TowerMeta, "app_id")
        if marker is not None and marker.value != TOWER_APP_ID:
            raise AppError("This database is not an Amnezia Tower database", 409)
    SQLModel.metadata.create_all(engine)
    orm._apply_column_migrations(engine)


def run_migrations(db_key: str) -> None:
    """Upgrade ``db_key`` (SQLite path or database URL) to Alembic head."""
    engine = orm.get_engine(db_key)
    _wait_for_database(engine)
    config = alembic_config(db_key)
    tables = set(inspect(engine).get_table_names())
    if "alembic_version" in tables:
        command.upgrade(config, "head")
        return
    if "tower_meta" in tables:
        _LOG.info("adopting existing pre-Alembic tower database")
        _adopt_legacy_database(db_key, engine)
        command.stamp(config, "head")
        return
    command.upgrade(config, "head")


__all__ = ["alembic_config", "run_migrations"]
