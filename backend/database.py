"""Tower SQLite database metadata, safe export and validated import."""
from __future__ import annotations

import datetime
import os
import shutil
import sqlite3
import tempfile
import time
from typing import Any

from . import core as _core
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v


def tower_info(db_path: str) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM tower_meta").fetchall()}
    finally:
        conn.close()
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
    """Validate that `path` is an intact Amnezia Tower SQLite database.

    Raises ManagementError with a clear message for corrupt, foreign, or
    outdated databases.
    """
    if not os.path.isfile(path) or os.path.getsize(path) < 100:
        raise ManagementError("Uploaded file is not a SQLite database", 400)
    try:
        with open(path, "rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise ManagementError(f"Cannot read database file: {exc}", 400) from exc
    if header != b"SQLite format 3\x00":
        raise ManagementError("Uploaded file is not a SQLite database", 400)
    uri = "file:" + os.path.abspath(path) + "?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        conn.row_factory = sqlite3.Row
        check = conn.execute("PRAGMA integrity_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise ManagementError("SQLite integrity check failed", 400)
        tables = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        required = {"tower_meta", "servers", "panel_users", "panel_user_services", "jobs"}
        if not required.issubset(tables):
            raise ManagementError("This SQLite file is not an Amnezia Tower database (missing tower tables)", 400)
        meta = {r["key"]: r["value"] for r in conn.execute(
            "SELECT key, value FROM tower_meta").fetchall()}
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
    except sqlite3.DatabaseError as exc:
        raise ManagementError(f"Invalid or corrupt SQLite database: {exc}", 400) from exc
    finally:
        if conn is not None:
            conn.close()


def export_tower_db(db_path: str) -> tuple[bytes, str, int]:
    """Create a consistent, validated tower SQLite snapshot."""
    info = tower_info(db_path)
    if int(info["schema_version"]) < TOWER_SCHEMA_VERSION:
        raise ManagementError("Tower database schema version is lower than the running panel", 500)
    tmp_dir = tempfile.mkdtemp(prefix="tower-export-")
    tmp_path = os.path.join(tmp_dir, "tower.db")
    try:
        src = _connect(db_path)
        try:
            dst = sqlite3.connect(tmp_path)
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
        finally:
            src.close()
        valid = validate_tower_db(tmp_path, require_current=True)
        with open(tmp_path, "rb") as fh:
            data = fh.read()
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        filename = f"amnezia-tower-v{valid['schema_version']}-{stamp}.db"
        return data, filename, int(valid["schema_version"])
    finally:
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
    """Validate and atomically copy a candidate tower SQLite DB into the live DB.

    The candidate must already be saved on disk. Lower schema versions and
    foreign databases are rejected before the live database is touched.
    """
    valid = validate_tower_db(candidate_path, require_current=True)
    src = sqlite3.connect("file:" + os.path.abspath(candidate_path) + "?mode=ro", uri=True, timeout=15)
    try:
        # Ensure the candidate is readable and includes all expected tables.
        src.execute("SELECT COUNT(*) FROM servers").fetchone()
        dst = _connect(db_path)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
    except sqlite3.DatabaseError as exc:
        raise ManagementError(f"Import failed: {exc}", 400) from exc
    finally:
        src.close()
    # Apply idempotent schema initialization without lowering a newer version.
    init_management_db(db_path)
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
        parent = os.path.dirname(path)
        if os.path.basename(parent).startswith("tower-import-"):
            shutil.rmtree(parent, ignore_errors=True)
        elif os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass
