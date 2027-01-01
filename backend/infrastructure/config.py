"""Environment-driven application settings (pydantic-settings)."""
from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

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
    dashboard_db: str = "/data/activity.db"
    dashboard_user: str = "admin"
    dashboard_password: str = ""

    # Legacy activity collector / local fallback monitoring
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
    def resolved_log_file(self) -> Path:
        if self.log_file:
            return Path(self.log_file)
        return Path(self.log_dir) / "amnezia-tower.log"


class LegacyConfig:
    """Attribute-compatible configuration object for legacy activity helpers."""

    def __init__(self, settings: Settings | None = None) -> None:
        s = settings or Settings()
        self._settings = s
        self.host = s.dashboard_host
        self.port = s.dashboard_port
        self.db_path = s.dashboard_db
        self.containers = s.containers
        self.dump_command = s.awg_dump_command
        self.docker_socket = s.docker_socket
        self.scrape_interval = s.scrape_interval
        self.tracker_interval = s.tracker_interval
        self.online_window = s.online_window
        self.retention_days = s.retention_days
        self.clients_file = s.clients_file
        self.clients_command = s.awg_clients_command
        self.clients_path = s.awg_clients_path
        self.server_name = s.server_name
        self.username = s.dashboard_user
        self.password = s.dashboard_password

    @classmethod
    def from_settings(cls, settings: Settings) -> "LegacyConfig":
        return cls(settings)


__all__ = ["Settings", "LegacyConfig"]
