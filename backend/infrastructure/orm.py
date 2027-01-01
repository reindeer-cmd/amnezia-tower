"""SQLModel ORM schema, SQLite engine/session management and migrations.

All application data access goes through these models and SQLAlchemy sessions;
there are no raw SQL data queries in the backend modules.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Index, UniqueConstraint, event, inspect
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from ..domain.constants import TOWER_APP_ID, TOWER_SCHEMA_VERSION
from ..domain.errors import ManagementError


class TowerMeta(SQLModel, table=True):
    __tablename__ = "tower_meta"
    key: str = Field(primary_key=True)
    value: str


class Server(SQLModel, table=True):
    __tablename__ = "servers"
    id: int | None = Field(default=None, primary_key=True)
    name: str
    ssh_host: str
    ssh_port: int = 22
    ssh_user: str
    ssh_password: str = ""
    container: str = "amnezia-awg2"
    client_endpoint_host: str | None = None
    client_endpoint_port: int | None = None
    client_dns: str = "1.1.1.1, 8.8.8.8"
    xray_container: str = "amnezia-xray"
    xray_client_endpoint_host: str | None = None
    xray_client_endpoint_port: int | None = None
    detected_port: int | None = None
    server_public_key: str | None = None
    subnet: str | None = None
    last_status: str = "unknown"
    last_error: str | None = None
    last_probe: int | None = None
    tracker_reachable: int = 0
    last_seen: int | None = None
    tracker_error: str | None = None
    created_at: int
    updated_at: int


class ManagedClient(SQLModel, table=True):
    __tablename__ = "managed_clients"
    __table_args__ = (UniqueConstraint("server_id", "client_id", name="uq_managed_server_client"),)
    id: int | None = Field(default=None, primary_key=True)
    server_id: int = Field(index=True)
    client_id: str
    name: str
    allowed_ip: str | None = None
    private_key: str
    psk: str
    created_at: int


class ServerService(SQLModel, table=True):
    __tablename__ = "server_services"
    server_id: int = Field(primary_key=True)
    service: str = Field(primary_key=True)
    enabled: int = 1
    config_json: str = "{}"
    updated_at: int = 0


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("idx_jobs_target", "target_type", "target_key", "status"),
        Index("idx_jobs_status", "status"),
    )
    id: int | None = Field(default=None, primary_key=True)
    kind: str
    target_type: str
    target_key: str
    action: str
    status: str = "queued"
    progress: int = 0
    message: str = ""
    result_json: str = ""
    error: str | None = None
    created_at: int
    started_at: int | None = None
    finished_at: int | None = None


class JobLock(SQLModel, table=True):
    __tablename__ = "job_locks"
    target_type: str = Field(primary_key=True)
    target_key: str = Field(primary_key=True)
    job_id: int = Field(index=True)


class PanelUser(SQLModel, table=True):
    __tablename__ = "panel_users"
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    note: str = ""
    enabled: int = 1
    expires_at: int | None = None
    data_limit_bytes: int = 0
    speed_limit_kbps: int = 0
    created_at: int
    updated_at: int


class PanelUserService(SQLModel, table=True):
    __tablename__ = "panel_user_services"
    __table_args__ = (
        UniqueConstraint("user_id", "server_id", "service", name="uq_panel_user_service"),
        Index("idx_panel_user_services_user", "user_id"),
    )
    id: int | None = Field(default=None, primary_key=True)
    user_id: int
    server_id: int
    service: str
    credential_json: str = "{}"
    created_at: int
    updated_at: int


class CloudflareSetting(SQLModel, table=True):
    __tablename__ = "cloudflare_settings"
    id: int = Field(primary_key=True)
    enabled: int = 0
    api_token: str = ""
    account_id: str = ""
    worker_name: str = ""
    worker_host: str = ""
    worker_edge_ip: str = ""
    ws_path: str = ""
    origin_host: str = ""
    origin_port: int = 8080
    updated_at: int = 0


class ServerHistory(SQLModel, table=True):
    __tablename__ = "server_history"
    __table_args__ = (Index("idx_server_history_server_ts", "server_id", "ts"),)
    id: int | None = Field(default=None, primary_key=True)
    server_id: int
    ts: int
    reachable: int = 0
    latency_ms: float | None = None
    hostname: str = ""
    os_name: str = ""
    uptime_s: int | None = None
    load1: float | None = None
    load5: float | None = None
    load15: float | None = None
    cpu_count: int | None = None
    mem_total: int | None = None
    mem_used: int | None = None
    disk_total: int | None = None
    disk_used: int | None = None
    net_rx: int | None = None
    net_tx: int | None = None
    docker_running: int = 0
    docker_total: int = 0
    awg_peers: int = 0
    awg_online: int = 0
    awg_rx: int = 0
    awg_tx: int = 0
    xray_clients: int = 0
    services_json: str = "{}"
    enforcer_json: str = "{}"
    error: str | None = None


class Peer(SQLModel, table=True):
    __tablename__ = "peers"
    public_key: str = Field(primary_key=True)
    container: str | None = None
    interface: str | None = None
    allowed_ip: str | None = None
    endpoint: str | None = None
    first_seen: int
    last_seen: int
    last_handshake: int = 0
    last_active: int = 0
    last_rx: int = 0
    last_tx: int = 0
    online: int = 0
    alias: str | None = None
    name_source: str | None = None
    present: int = 1


class Sample(SQLModel, table=True):
    __tablename__ = "samples"
    __table_args__ = (
        Index("idx_samples_ts", "ts"),
        Index("idx_samples_peer_ts", "public_key", "ts"),
    )
    ts: int = Field(primary_key=True)
    public_key: str = Field(primary_key=True)
    container: str | None = None
    interface: str | None = None
    rx: int = 0
    tx: int = 0
    handshake: int = 0
    online: int = 0
    endpoint: str | None = None
    rx_delta: int = 0
    tx_delta: int = 0
    dt: int = 0


class Snapshot(SQLModel, table=True):
    __tablename__ = "snapshots"
    __table_args__ = (Index("idx_snapshots_ts", "ts"),)
    ts: int = Field(primary_key=True)
    online: int = 0
    online_max: int = 0
    active_24h: int = 0
    active_30d: int = 0
    total_peers: int = 0
    rx_total: int = 0
    tx_total: int = 0
    rx_delta: int = 0
    tx_delta: int = 0
    dt: int = 0
    status: int = 1
    error: str | None = None


class Event(SQLModel, table=True):
    __tablename__ = "events"
    __table_args__ = (Index("idx_events_ts", "ts"),)
    id: int | None = Field(default=None, primary_key=True)
    ts: int
    public_key: str
    type: str
    endpoint: str | None = None
    allowed_ip: str | None = None


_ENGINES: dict[str, Engine] = {}
_ENGINES_LOCK = threading.Lock()
_INITIALIZED: set[str] = set()


def _path_key(db_path: str) -> str:
    return os.path.abspath(db_path)


def _connect_args() -> dict[str, object]:
    return {"check_same_thread": False, "timeout": 15}


def get_engine(db_path: str) -> Engine:
    path = _path_key(db_path)
    with _ENGINES_LOCK:
        engine = _ENGINES.get(path)
        if engine is not None:
            return engine
        parent = Path(path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{path}", connect_args=_connect_args(), future=True)

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=8000")
            finally:
                cursor.close()

        _ENGINES[path] = engine
        return engine


def dispose_engine(db_path: str) -> None:
    path = _path_key(db_path)
    with _ENGINES_LOCK:
        engine = _ENGINES.pop(path, None)
        _INITIALIZED.discard(path)
    if engine is not None:
        engine.dispose()


@contextmanager
def session_scope(db_path: str) -> Iterator[Session]:
    session = Session(get_engine(db_path))
    try:
        yield session
    finally:
        session.close()


def session_for(db_path: str) -> Session:
    return Session(get_engine(db_path))


def row_dict(obj: SQLModel | None) -> dict | None:
    if obj is None:
        return None
    return obj.model_dump()


# Idempotent column migrations for databases created by older versions.
_COLUMN_MIGRATIONS: dict[str, dict[str, str]] = {
    "servers": {
        "xray_container": "TEXT NOT NULL DEFAULT 'amnezia-xray'",
        "xray_client_endpoint_host": "TEXT",
        "xray_client_endpoint_port": "INTEGER",
        "tracker_reachable": "INTEGER NOT NULL DEFAULT 0",
        "last_seen": "INTEGER",
        "tracker_error": "TEXT",
    },
    "peers": {
        "last_active": "INTEGER NOT NULL DEFAULT 0",
        "name_source": "TEXT",
    },
}


def _apply_column_migrations(engine: Engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _COLUMN_MIGRATIONS.items():
            if table not in tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            for column, ddl in columns.items():
                if column not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def initialize_database(db_path: str) -> None:
    """Create/upgrade schema idempotently and ensure tower metadata."""
    engine = get_engine(db_path)
    SQLModel.metadata.create_all(engine)
    _apply_column_migrations(engine)
    with session_scope(db_path) as session:
        meta = {row.key: row.value for row in session.exec(select(TowerMeta)).all()}
        if meta.get("app_id") and meta["app_id"] != TOWER_APP_ID:
            raise ManagementError("This SQLite file is not an Amnezia Tower database", 409)
        app_row = session.get(TowerMeta, "app_id")
        if app_row is None:
            session.add(TowerMeta(key="app_id", value=TOWER_APP_ID))
        else:
            app_row.value = TOWER_APP_ID
        try:
            existing_version = int(meta.get("schema_version") or 0)
        except ValueError:
            existing_version = 0
        version = max(existing_version, TOWER_SCHEMA_VERSION)
        version_row = session.get(TowerMeta, "schema_version")
        if version_row is None:
            session.add(TowerMeta(key="schema_version", value=str(version)))
        else:
            version_row.value = str(version)
        if session.get(CloudflareSetting, 1) is None:
            session.add(CloudflareSetting(id=1))
        session.commit()
    _INITIALIZED.add(_path_key(db_path))


def database_initialized(db_path: str) -> bool:
    return _path_key(db_path) in _INITIALIZED


__all__ = [
    "TowerMeta", "Server", "ManagedClient", "ServerService", "Job", "JobLock",
    "PanelUser", "PanelUserService", "CloudflareSetting", "ServerHistory",
    "Peer", "Sample", "Snapshot", "Event",
    "get_engine", "dispose_engine", "session_scope", "session_for", "row_dict",
    "initialize_database", "database_initialized",
]
