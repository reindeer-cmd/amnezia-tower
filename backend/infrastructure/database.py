"""Tower database metadata, safe export and validated import.

Application data is accessed through SQLModel ORM. Exports are always produced
as portable SQLite snapshots (from SQLite via the online backup API, or from
PostgreSQL by copying ORM rows into a fresh migrated SQLite snapshot). Imports
validate that SQLite snapshot and then apply it to either the SQLite file or the
configured PostgreSQL database.
"""
from __future__ import annotations

import datetime
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, SQLModel, select

from ..domain.constants import TOWER_APP_ID, TOWER_SCHEMA_VERSION
from ..domain.errors import AppError
from . import core as _core
from . import orm

for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v


def _meta_map(db_key: str) -> dict[str, str]:
    with orm.session_scope(db_key) as session:
        return {row.key: row.value for row in session.exec(select(orm.TowerMeta)).all()}


def _database_location(db_key: str) -> tuple[str, str, str]:
    if orm.is_database_url(db_key):
        url = make_url(db_key)
        backend = "postgres" if url.get_backend_name().startswith("postgres") else url.get_backend_name()
        filename = url.database or url.get_backend_name()
        location = url.render_as_string(hide_password=True)
        return backend, filename, location
    return "sqlite", os.path.basename(db_key), os.path.abspath(db_key)


def tower_info(db_key: str) -> dict[str, Any]:
    meta = _meta_map(db_key)
    try:
        version = int(meta.get("schema_version") or 0)
    except ValueError:
        version = 0
    backend, filename, location = _database_location(db_key)
    return {
        "app_id": meta.get("app_id") or TOWER_APP_ID,
        "schema_version": version,
        "current_schema_version": TOWER_SCHEMA_VERSION,
        "compatible": version >= TOWER_SCHEMA_VERSION,
        "filename": filename,
        "backend": backend,
        "location": location,
    }


def validate_tower_db(path: str, require_current: bool = True) -> dict[str, Any]:
    """Validate that `path` is an intact Amnezia Tower SQLite database."""
    if not os.path.isfile(path) or os.path.getsize(path) < 100:
        raise AppError("Uploaded file is not a SQLite database", 400)
    try:
        with open(path, "rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise AppError(f"Cannot read database file: {exc}", 400) from exc
    if header != b"SQLite format 3\x00":
        raise AppError("Uploaded file is not a SQLite database", 400)
    engine = create_engine(
        f"sqlite:///{os.path.abspath(path)}",
        connect_args={"timeout": 10, "check_same_thread": False},
        future=True,
    )
    try:
        with engine.connect() as conn:
            check = conn.exec_driver_sql("PRAGMA integrity_check").scalar()
            if not check or str(check).lower() != "ok":
                raise AppError("SQLite integrity check failed", 400)
        tables = set(inspect(engine).get_table_names())
        required = {"tower_meta", "servers", "panel_users", "panel_user_services", "jobs", "job_locks"}
        if not required.issubset(tables):
            raise AppError("This SQLite file is not an Amnezia Tower database (missing tower tables)", 400)
        with Session(engine) as session:
            meta = {row.key: row.value for row in session.exec(select(orm.TowerMeta)).all()}
        app_id = str(meta.get("app_id") or "")
        if app_id != TOWER_APP_ID:
            raise AppError("This SQLite file is not an Amnezia Tower database (app marker mismatch)", 400)
        try:
            version = int(meta.get("schema_version") or 0)
        except (TypeError, ValueError) as exc:
            raise AppError("Tower database has an invalid schema version", 400) from exc
        if require_current and version < TOWER_SCHEMA_VERSION:
            raise AppError(
                f"Tower database schema version {version} is lower than the required version "
                f"{TOWER_SCHEMA_VERSION}",
                409,
            )
        return {"app_id": app_id, "schema_version": version, "tables": sorted(tables)}
    except AppError:
        raise
    except SQLAlchemyError as exc:
        raise AppError(f"Invalid or corrupt SQLite database: {exc}", 400) from exc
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


def _read_all_rows(src_engine) -> list[tuple[Any, list[dict[str, Any]]]]:  # type: ignore[no-untyped-def]
    metadata = SQLModel.metadata
    result: list[tuple[Any, list[dict[str, Any]]]] = []
    with src_engine.connect() as src:
        for table in metadata.sorted_tables:
            rows = [dict(row) for row in src.execute(table.select()).mappings().all()]
            result.append((table, rows))
    return result


def _replace_tables_from_snapshot(candidate_path: str, target_key: str) -> None:
    """Replace all tower rows in a PostgreSQL target with snapshot rows."""
    source_rows = _read_all_rows(orm.get_engine(candidate_path))
    target_engine = orm.get_engine(target_key)
    metadata = SQLModel.metadata
    with target_engine.begin() as dst:
        for table in reversed(metadata.sorted_tables):
            dst.execute(table.delete())
        for table, rows in source_rows:
            if rows:
                dst.execute(table.insert(), rows)
    orm.reset_sequences(target_key)


def _is_postgres_key(db_key: str) -> bool:
    return orm.is_database_url(db_key) and not str(db_key).lower().startswith("sqlite")


def export_tower_db(db_key: str) -> tuple[bytes, str, int]:
    """Create a consistent, validated portable SQLite snapshot of the tower DB."""
    info = tower_info(db_key)
    if int(info["schema_version"]) < TOWER_SCHEMA_VERSION:
        raise AppError("Tower database schema version is lower than the running panel", 500)
    tmp_dir = tempfile.mkdtemp(prefix="tower-export-")
    tmp_path = os.path.join(tmp_dir, "tower.db")
    try:
        if _is_postgres_key(db_key):
            from . import migrations as migration_ops

            orm.dispose_engine(tmp_path)
            migration_ops.run_migrations(tmp_path)
            source_rows = _read_all_rows(orm.get_engine(db_key))
            snapshot_engine = orm.get_engine(tmp_path)
            with snapshot_engine.begin() as dst:
                for table, rows in source_rows:
                    if rows:
                        dst.execute(table.insert(), rows)
            # Flush WAL pages into the main SQLite file before reading bytes.
            with snapshot_engine.connect() as conn:
                conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
            snapshot_engine.dispose()
            orm.dispose_engine(tmp_path)
        else:
            _copy_database(db_key, tmp_path)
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
        raise AppError("No database file uploaded", 400)
    if len(data) > 256 * 1024 * 1024:
        raise AppError("Database file is too large (max 256 MB)", 413)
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


def inject_import_job(
    candidate_path: str,
    job: dict[str, Any],
    logs: list[dict[str, Any]] | None = None,
) -> None:
    """Embed the running import job (and its locks/logs) in the snapshot.

    This keeps ``GET /api/jobs/{id}`` and its history available throughout the
    import instead of disappearing while the live database is replaced, and
    ensures PostgreSQL sequences see the explicit job id.
    """
    job_id = int(job["id"])
    now = int(time.time())
    with orm.session_scope(candidate_path) as session:
        session.execute(delete(orm.JobLock))
        session.execute(delete(orm.JobLog).where(orm.JobLog.job_id == job_id))
        row = session.get(orm.Job, job_id)
        if row is None:
            row = orm.Job(id=job_id)
            session.add(row)
        row.kind = str(job.get("kind") or "database")
        row.target_type = str(job.get("target_type") or "database")
        row.target_key = str(job.get("target_key") or "tower")
        row.action = str(job.get("action") or "import-db")
        row.status = "running"
        row.progress = max(int(job.get("progress") or 0), 20)
        row.message = str(job.get("message") or "Applying validated tower database…")
        row.result_json = ""
        row.error = None
        row.created_at = int(job.get("created_at") or now)
        row.started_at = job.get("started_at") or now
        row.finished_at = None
        for entry in logs or []:
            session.add(orm.JobLog(
                job_id=job_id,
                ts=int(entry.get("ts") or now),
                level=str(entry.get("level") or "info"),
                progress=entry.get("progress"),
                message=str(entry.get("message") or ""),
            ))
        if not logs:
            session.add(orm.JobLog(
                job_id=job_id,
                ts=now,
                level="info",
                progress=int(row.progress),
                message=row.message,
            ))
        locks = job.get("locks") or [
            {"target_type": row.target_type, "target_key": row.target_key}
        ]
        seen: set[tuple[str, str]] = set()
        for lock in locks:
            target_type = str(lock.get("target_type") or row.target_type)
            target_key = str(lock.get("target_key") or row.target_key)
            pair = (target_type, target_key)
            if pair in seen:
                continue
            seen.add(pair)
            session.add(orm.JobLock(
                job_id=job_id,
                target_type=target_type,
                target_key=target_key,
            ))
        session.commit()


def import_tower_db(candidate_path: str, db_key: str) -> dict[str, Any]:
    """Validate and apply a candidate tower SQLite snapshot to the live DB."""
    valid = validate_tower_db(candidate_path, require_current=True)
    try:
        with orm.session_scope(candidate_path) as session:
            session.exec(select(orm.Server).limit(1)).first()
        if _is_postgres_key(db_key):
            _replace_tables_from_snapshot(candidate_path, db_key)
            orm.initialize_database(db_key)
        else:
            # Ensure any cached live engine is flushed before replacing the file.
            orm.dispose_engine(db_key)
            _copy_database(candidate_path, db_key)
            orm.initialize_database(db_key)
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AppError(f"Import failed: {exc}", 400) from exc
    info = tower_info(db_key)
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
