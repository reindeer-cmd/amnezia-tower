"""Environment-driven application settings (pydantic-settings)."""
from __future__ import annotations

import socket
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables / ``.env``."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # HTTP / deployment
    dashboard_host: str = "0.0.0.0"
    dashboard_port: int = 8080
    dashboard_user: str = "admin"
    dashboard_password: str = ""

    # Database backend selection: sqlite (default) or postgres.
    dashboard_db_backend: str = "sqlite"
    dashboard_db: str = "/data/activity.db"
    dashboard_database_url: str = ""
    postgres_host: str = "postgres"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = "amnezia_tower"
    postgres_user: str = "amnezia"
    postgres_password: str = "amnezia"

    # Activity collector / local fallback monitoring
    awg_containers: str = "amnezia-awg2"
    awg_dump_command: str | None = None
    awg_clients_command: str | None = None
    awg_clients_path: str | None = None
    clients_file: str = Field(default_factory=lambda: str(_REPO_ROOT / "clients.json"))
    docker_socket: str = "/var/run/docker.sock"
    scrape_interval: int = 20
    tracker_interval: int = 60
    quota_interval: int = 60
    online_window: int = 300
    retention_days: int = 30
    server_name: str = Field(default_factory=socket.gethostname)

    # Logging
    log_level: str = "INFO"
    log_dir: str = "/data/logs"
    log_file: str | None = None
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5

    # Background jobs
    job_workers: int = 4

    @field_validator(
        "awg_dump_command", "awg_clients_command", "awg_clients_path", "log_file",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> str:
        return str(value or "INFO").strip().upper() or "INFO"

    @field_validator("dashboard_db_backend", mode="before")
    @classmethod
    def _normalize_db_backend(cls, value: Any) -> str:
        text = str(value or "sqlite").strip().lower()
        if text in ("sqlite", "sqlite3"):
            return "sqlite"
        if text in ("postgres", "postgresql", "psql", "pg"):
            return "postgres"
        raise ValueError("DASHBOARD_DB_BACKEND must be 'sqlite' or 'postgres'")

    @model_validator(mode="after")
    def _resolve_database(self) -> "Settings":
        url = str(self.dashboard_database_url or "").strip()
        configured = str(self.dashboard_db or "").strip()
        if url:
            self.dashboard_database_url = url
            self.dashboard_db = url
            configured = url
        if "://" in configured:
            lower = configured.lower()
            if lower.startswith(("postgresql", "postgres")):
                self.dashboard_db_backend = "postgres"
            elif lower.startswith("sqlite"):
                self.dashboard_db_backend = "sqlite"
            return self
        if self.dashboard_db_backend == "postgres":
            user = quote(str(self.postgres_user), safe="")
            password = quote(str(self.postgres_password), safe="")
            host = str(self.postgres_host).strip()
            port = int(self.postgres_port)
            database = quote(str(self.postgres_db), safe="")
            self.dashboard_db = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database}"
        return self

    @model_validator(mode="after")
    def _clamp(self) -> "Settings":
        self.scrape_interval = max(5, int(self.scrape_interval))
        self.tracker_interval = max(15, int(self.tracker_interval))
        self.quota_interval = max(5, int(self.quota_interval))
        self.online_window = max(30, int(self.online_window))
        self.retention_days = max(1, int(self.retention_days))
        self.job_workers = max(1, int(self.job_workers))
        self.log_max_bytes = max(1024, int(self.log_max_bytes))
        self.log_backup_count = max(0, int(self.log_backup_count))
        return self

    @property
    def containers(self) -> list[str]:
        items = [c.strip() for c in str(self.awg_containers or "").split(",") if c.strip()]
        return items or ["amnezia-awg2"]

    @property
    def database_backend(self) -> str:
        key = str(self.dashboard_db or "")
        if "://" in key:
            return "postgres" if key.lower().startswith(("postgresql", "postgres")) else "sqlite"
        return self.dashboard_db_backend

    @property
    def resolved_database_location(self) -> str:
        key = str(self.dashboard_db or "")
        if "://" not in key:
            return key
        try:
            from sqlalchemy.engine import make_url

            return make_url(key).render_as_string(hide_password=True)
        except Exception:  # noqa: BLE001
            return key.split("@")[-1]

    @property
    def resolved_log_file(self) -> Path:
        if self.log_file:
            return Path(self.log_file)
        return Path(self.log_dir) / "amnezia-tower.log"


__all__ = ["Settings"]
