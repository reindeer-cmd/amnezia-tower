"""Pydantic request/response and background-action models."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Protocol = Literal["awg", "xray"]
ServiceId = Literal["awg", "xray", "cloudflare", "dns", "telegram_mt", "telegram_web"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------------------
# Jobs and locking
# ---------------------------------------------------------------------------


class LockTarget(BaseModel):
    target_type: str
    target_key: str


class JobSpec(StrictModel):
    kind: str
    action: str
    target_type: str
    target_key: str
    locks: list[LockTarget] = Field(default_factory=list)
    exclusive: bool = False


class JobModel(ApiModel):
    id: int
    kind: str
    target_type: str
    target_key: str
    target: str
    action: str
    status: str
    progress: int
    message: str = ""
    error: str | None = None
    created_at: int = 0
    started_at: int | None = None
    finished_at: int | None = None
    has_result: bool = False
    result: Any | None = None
    locks: list[LockTarget] = Field(default_factory=list)


class JobEnvelope(ApiModel):
    job: JobModel


class JobListEnvelope(ApiModel):
    jobs: list[JobModel]


class JobLogModel(ApiModel):
    id: int
    job_id: int
    ts: int
    level: str
    progress: int | None = None
    message: str


class JobLogListEnvelope(ApiModel):
    logs: list[JobLogModel]


class EntityJobEnvelope(JobEnvelope):
    user: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Servers
# ---------------------------------------------------------------------------


class ServerCreate(StrictModel):
    name: str
    ssh_host: str
    ssh_port: int = Field(default=22, ge=1, le=65535)
    ssh_user: str
    ssh_auth: Literal["password", "key"] = "password"
    ssh_password: str = ""
    container: str = "amnezia-awg2"
    client_endpoint_host: str | None = None
    client_endpoint_port: int | None = Field(default=None, ge=1, le=65535)
    client_dns: str = "1.1.1.1, 8.8.8.8"
    xray_container: str = "amnezia-xray"
    xray_client_endpoint_host: str | None = None
    xray_client_endpoint_port: int | None = Field(default=None, ge=1, le=65535)


class ServerUpdate(StrictModel):
    name: str | None = None
    ssh_host: str | None = None
    ssh_port: int | None = Field(default=None, ge=1, le=65535)
    ssh_user: str | None = None
    ssh_auth: Literal["password", "key"] | None = None
    ssh_password: str | None = None
    container: str | None = None
    client_endpoint_host: str | None = None
    client_endpoint_port: int | None = Field(default=None, ge=1, le=65535)
    client_dns: str | None = None
    xray_container: str | None = None
    xray_client_endpoint_host: str | None = None
    xray_client_endpoint_port: int | None = Field(default=None, ge=1, le=65535)


class ServerInstallRequest(StrictModel):
    port: int | None = Field(default=None, ge=1, le=65535)
    subnet: str = "10.8.1.0/24"


class ServerProvisionRequest(StrictModel):
    services: list[ServiceId] | None = None
    deploy_cloudflare: bool = False


class RawUserCreateRequest(StrictModel):
    name: str
    protocol: Protocol = "awg"


class RawUserClientRequest(StrictModel):
    client_id: str
    protocol: Protocol = "awg"


class RawUserRenameRequest(RawUserClientRequest):
    name: str


# ---------------------------------------------------------------------------
# Services / Cloudflare
# ---------------------------------------------------------------------------


class ServiceConfigUpdate(StrictModel):
    config_mode: Literal["default", "preset", "custom"] | None = None
    preset_id: int | None = None
    # AWG
    subnet: str | None = None
    Jc: int | str | None = None
    Jmin: int | str | None = None
    Jmax: int | str | None = None
    S1: int | str | None = None
    S2: int | str | None = None
    S3: int | str | None = None
    S4: int | str | None = None
    H1: int | str | None = None
    H2: int | str | None = None
    H3: int | str | None = None
    H4: int | str | None = None
    I1: str | None = None
    I2: str | None = None
    I3: str | None = None
    I4: str | None = None
    I5: str | None = None
    ContentPaddingAddition: str | None = None
    RekeyAfterTime: str | None = None
    RekeyTimeout: str | None = None
    RejectAfterTime: str | None = None
    KeepaliveTimeout: str | None = None
    MaxHandshakeAttempts: str | None = None
    RandomTrailers: str | None = None
    DisableCookies: str | None = None
    # Cloudflare
    enabled: bool | None = None
    api_token: str | None = None
    clear_token: bool | None = None
    account_id: str | None = None
    worker_name: str | None = None
    worker_host: str | None = None
    worker_edge_ip: str | None = None
    ws_path: str | None = None
    origin_host: str | None = None
    origin_port: int | None = None
    # DNS
    container: str | None = None
    # Telegram MTProxy
    port: int | None = None
    transport_mode: str | None = None
    tls_domain: str | None = None
    public_host: str | None = None
    tag: str | None = None
    workers_mode: str | None = None
    workers: int | str | None = None
    secret: str | None = None
    regenerate_secret: bool | None = None
    # Telegram Web proxy
    hostname: str | None = None
    acme_email: str | None = None
    carrier_mode: str | None = None
    http_port: int | None = None
    https_port: int | None = None
    # Xray core (matches Amnezia client transport/security/flow/xhttp/mKCP fields)
    release: str | None = None
    transport: str | None = None
    security: str | None = None
    flow: str | None = None
    sni: str | None = None
    fingerprint: str | None = None
    alpn: str | None = None
    xhttp_mode: str | None = None
    xhttp_host: str | None = None
    xhttp_path: str | None = None
    xhttp_uplink_method: str | None = None
    xhttp_disable_grpc: bool | None = None
    xhttp_disable_sse: bool | None = None
    mkcp_tti: int | str | None = None
    mkcp_mtu: int | str | None = None
    mkcp_uplink_capacity: int | str | None = None
    mkcp_downlink_capacity: int | str | None = None
    mkcp_cwnd_multiplier: int | str | None = None
    mkcp_max_sending_window: int | str | None = None


class ConfigPresetCreate(StrictModel):
    service: str
    name: str
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class ConfigPresetUpdate(StrictModel):
    name: str | None = None
    description: str | None = None
    config: dict[str, Any] | None = None
    is_default: bool | None = None


class ServicePresetConfigRequest(StrictModel):
    config: dict[str, Any] = Field(default_factory=dict)


class ServiceSavePresetRequest(StrictModel):
    name: str
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)


class CloudflareConfigUpdate(StrictModel):
    enabled: bool | None = None
    api_token: str | None = None
    clear_token: bool | None = None
    account_id: str | None = None
    worker_name: str | None = None
    worker_host: str | None = None
    worker_edge_ip: str | None = None
    ws_path: str | None = None
    origin_host: str | None = None
    origin_port: int | None = None


class CloudflareDeployRequest(StrictModel):
    server_id: int | None = None


# ---------------------------------------------------------------------------
# Unified panel users
# ---------------------------------------------------------------------------


class PanelAssignmentIn(StrictModel):
    server_id: int
    services: list[str] | None = None
    service: str | None = None


class PanelUserCreate(StrictModel):
    name: str
    note: str = ""
    enabled: bool = True
    expires_at: int | float | str | None = None
    data_limit_bytes: int | float | str | None = None
    data_limit_gb: int | float | str | None = None
    speed_limit_kbps: int | float | str | None = None
    speed_limit_mbps: int | float | str | None = None
    assignments: list[PanelAssignmentIn] = Field(default_factory=list)


class PanelUserUpdate(StrictModel):
    name: str | None = None
    note: str | None = None
    enabled: bool | None = None
    expires_at: int | float | str | None = None
    data_limit_bytes: int | float | str | None = None
    data_limit_gb: int | float | str | None = None
    speed_limit_kbps: int | float | str | None = None
    speed_limit_mbps: int | float | str | None = None
    assignments: list[PanelAssignmentIn] | None = None


class PanelUserConfigRequest(StrictModel):
    server_id: int
    service: str


class ConfigPresetListEnvelope(ApiModel):
    presets: list[dict[str, Any]]


class ConfigPresetEnvelope(ApiModel):
    preset: dict[str, Any]


# ---------------------------------------------------------------------------
# Generic response envelopes
# ---------------------------------------------------------------------------


class HealthResponse(ApiModel):
    ok: bool


class ServerListEnvelope(ApiModel):
    servers: list[dict[str, Any]]


class ServerEnvelope(ApiModel):
    server: dict[str, Any]
    probe: dict[str, Any] | None = None


class ServerDetailEnvelope(ApiModel):
    detail: dict[str, Any]


class ServersEnvelope(ApiModel):
    service: str
    config: dict[str, Any]
    services: dict[str, Any]


class ServiceLogsEnvelope(ApiModel):
    ok: bool
    service: str
    container: str = ""
    logs: str = ""


class RawUserListEnvelope(ApiModel):
    protocol: str
    users: list[dict[str, Any]]


class PanelUserListEnvelope(ApiModel):
    users: list[dict[str, Any]]


class PanelUserEnvelope(ApiModel):
    user: dict[str, Any]


class DatabaseInfo(ApiModel):
    app_id: str
    schema_version: int
    current_schema_version: int
    compatible: bool
    filename: str | None = None
    backend: str = "sqlite"
    location: str | None = None


class DatabaseEnvelope(ApiModel):
    database: DatabaseInfo


class CloudflareEnvelope(ApiModel):
    cloudflare: dict[str, Any]


class ErrorResponse(ApiModel):
    error: str


__all__ = [
    "Protocol",
    "ServiceId",
    "StrictModel",
    "ApiModel",
    "LockTarget",
    "JobSpec",
    "JobModel",
    "JobEnvelope",
    "JobListEnvelope",
    "JobLogModel",
    "JobLogListEnvelope",
    "EntityJobEnvelope",
    "ServerCreate",
    "ServerUpdate",
    "ServerInstallRequest",
    "ServerProvisionRequest",
    "RawUserCreateRequest",
    "RawUserClientRequest",
    "RawUserRenameRequest",
    "ServiceConfigUpdate",
    "CloudflareConfigUpdate",
    "CloudflareDeployRequest",
    "PanelAssignmentIn",
    "PanelUserCreate",
    "PanelUserUpdate",
    "PanelUserConfigRequest",
    "HealthResponse",
    "ServerListEnvelope",
    "ServerEnvelope",
    "ServerDetailEnvelope",
    "ServersEnvelope",
    "ServiceLogsEnvelope",
    "RawUserListEnvelope",
    "PanelUserListEnvelope",
    "PanelUserEnvelope",
    "DatabaseInfo",
    "DatabaseEnvelope",
    "CloudflareEnvelope",
    "ErrorResponse",
]
