"""Tower SQLite database metadata, safe export and validated import.

Application data is accessed through SQLModel ORM; the SQLite online backup API
is used only to copy consistent database files for export/import.
"""
from __future__ import annotations

import datetime
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from ..domain.constants import TOWER_APP_ID, TOWER_SCHEMA_VERSION
from ..domain.errors import ManagementError
from . import core as _core
from . import orm

for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v


def _meta_map(db_path: str) -> dict[str, str]:
    with orm.session_scope(db_path) as session:
        return {row.key: row.value for row in session.exec(select(orm.TowerMeta)).all()}


def tower_info(db_path: str) -> dict[str, Any]:
    meta = _meta_map(db_path)
    try:
        version = int(meta.get("schema_version") or 0)
    except ValueError:
        version = 0
    return {
        "app_id": meta.get("app_id") or TOWER_APP_ID,
        "schema_version": version,
        "current_schema_version": TOWER_SCHEMA_VERSION,
        "compatible": version >= TOWER_SCHEMA_VERSION,
        "filename": os.path.basename(db_path),
    }


def validate_tower_db(path: str, require_current: bool = True) -> dict[str, Any]:
    """Validate that `path` is an intact Amnezia Tower SQLite database."""
    if not os.path.isfile(path) or os.path.getsize(path) < 100:
        raise ManagementError("Uploaded file is not a SQLite database", 400)
    try:
        with open(path, "rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise ManagementError(f"Cannot read database file: {exc}", 400) from exc
    if header != b"SQLite format 3\x00":
        raise ManagementError("Uploaded file is not a SQLite database", 400)
    engine = create_engine(
        f"sqlite:///{os.path.abspath(path)}",
        connect_args={"timeout": 10, "check_same_thread": False},
        future=True,
    )
    try:
        with engine.connect() as conn:
            check = conn.exec_driver_sql("PRAGMA integrity_check").scalar()
            if not check or str(check).lower() != "ok":
                raise ManagementError("SQLite integrity check failed", 400)
        tables = set(inspect(engine).get_table_names())
        required = {"tower_meta", "servers", "panel_users", "panel_user_services", "jobs", "job_locks"}
        if not required.issubset(tables):
            raise ManagementError("This SQLite file is not an Amnezia Tower database (missing tower tables)", 400)
        with Session(engine) as session:
            meta = {row.key: row.value for row in session.exec(select(orm.TowerMeta)).all()}
        app_id = str(meta.get("app_id") or "")
        if app_id != TOWER_APP_ID:
            raise ManagementError("This SQLite file is not an Amnezia Tower database (app marker mismatch)", 400)
        try:
            version = int(meta.get("schema_version") or 0)
        except (TypeError, ValueError) as exc:
            raise ManagementError("Tower database has an invalid schema version", 400) from exc
        if require_current and version < TOWER_SCHEMA_VERSION:
            raise ManagementError(
                f"Tower database schema version {version} is lower than the required version "
                f"{TOWER_SCHEMA_VERSION}",
                409,
            )
        return {"app_id": app_id, "schema_version": version, "tables": sorted(tables)}
    except ManagementError:
        raise
    except SQLAlchemyError as exc:
        raise ManagementError(f"Invalid or corrupt SQLite database: {exc}", 400) from exc
    finally:
        engine.dispose()


def _copy_database(src_path: str, dst_path: str) -> None:
    src_engine = orm.get_engine(src_path)
    dst_engine = orm.get_engine(dst_path)
    src_raw = src_engine.raw_connection()
    try:
        dst_raw = dst_engine.raw_connection()
        try:
            src_raw.driver_connection.backup(dst_raw.driver_connection)
        finally:
            dst_raw.close()
    finally:
        src_raw.close()
    if os.path.abspath(src_path) != os.path.abspath(dst_path):
        orm.dispose_engine(dst_path)


def export_tower_db(db_path: str) -> tuple[bytes, str, int]:
    """Create a consistent, validated tower SQLite snapshot."""
    info = tower_info(db_path)
    if int(info["schema_version"]) < TOWER_SCHEMA_VERSION:
        raise ManagementError("Tower database schema version is lower than the running panel", 500)
    tmp_dir = tempfile.mkdtemp(prefix="tower-export-")
    tmp_path = os.path.join(tmp_dir, "tower.db")
    try:
        _copy_database(db_path, tmp_path)
        valid = validate_tower_db(tmp_path, require_current=True)
        with open(tmp_path, "rb") as fh:
            data = fh.read()
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        filename = f"amnezia-tower-v{valid['schema_version']}-{stamp}.db"
        return data, filename, int(valid["schema_version"])
    finally:
        orm.dispose_engine(tmp_path)
        shutil.rmtree(tmp_dir, ignore_errors=True)


def save_import_candidate(data: bytes) -> str:
    if not data:
        raise ManagementError("No database file uploaded", 400)
    if len(data) > 256 * 1024 * 1024:
        raise ManagementError("Database file is too large (max 256 MB)", 413)
    tmp_dir = tempfile.mkdtemp(prefix="tower-import-")
    path = os.path.join(tmp_dir, "upload.db")
    with open(path, "wb") as fh:
        fh.write(data)
    try:
        validate_tower_db(path, require_current=True)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    return path


def import_tower_db(candidate_path: str, db_path: str) -> dict[str, Any]:
    """Validate and copy a candidate tower SQLite DB into the live DB."""
    valid = validate_tower_db(candidate_path, require_current=True)
    try:
        with orm.session_scope(candidate_path) as session:
            session.exec(select(orm.Server).limit(1)).first()
        # Ensure any cached live engine is flushed before replacing the file.
        orm.dispose_engine(db_path)
        _copy_database(candidate_path, db_path)
        orm.initialize_database(db_path)
    except ManagementError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ManagementError(f"Import failed: {exc}", 400) from exc
    info = tower_info(db_path)
    return {
        "ok": True,
        "imported_schema_version": int(valid["schema_version"]),
        "schema_version": int(info["schema_version"]),
        "current_schema_version": TOWER_SCHEMA_VERSION,
        "imported_at": int(time.time()),
    }


def cleanup_import_candidate(path: str | None) -> None:
    if not path:
        return
    try:
        orm.dispose_engine(path)
        parent = os.path.dirname(path)
        if os.path.basename(parent).startswith("tower-import-"):
            shutil.rmtree(parent, ignore_errors=True)
        elif os.path.exists(path):
            Path(path).unlink()
    except OSError:
        pass
