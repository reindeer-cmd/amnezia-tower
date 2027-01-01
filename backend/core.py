#!/usr/bin/env python3
"""SSH-based AmneziaWG server, config and user management for the dashboard.

Uses the system ssh/sshpass client inside the dashboard container. Requires no
third-party Python packages.
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import secrets
import sqlite3
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from typing import Any

AWG_PARAM_KEYS = [
    "Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4",
    "I1", "I2", "I3", "I4", "I5", "HeaderProtectionKey", "ContentPaddingAddition",
    "RekeyAfterTime", "RekeyTimeout", "RejectAfterTime", "KeepaliveTimeout",
    "MaxHandshakeAttempts", "RandomTrailers", "DisableCookies",
]
INTERFACE_ORDER = [
    "PrivateKey", "Address", "ListenPort", "Jc", "Jmin", "Jmax",
    "S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4",
    "HeaderProtectionKey", "ContentPaddingAddition", "RekeyAfterTime",
    "RekeyTimeout", "RejectAfterTime", "KeepaliveTimeout", "MaxHandshakeAttempts",
    "RandomTrailers", "DisableCookies",
]
PEER_ORDER = ["PublicKey", "PresharedKey", "AllowedIPs", "Endpoint", "PersistentKeepalive"]

TOWER_APP_ID = "amnezia-tower"
TOWER_SCHEMA_VERSION = 2

MANAGEMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS tower_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS server_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    reachable INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL,
    hostname TEXT NOT NULL DEFAULT '',
    os_name TEXT NOT NULL DEFAULT '',
    uptime_s INTEGER,
    load1 REAL,
    load5 REAL,
    load15 REAL,
    cpu_count INTEGER,
    mem_total INTEGER,
    mem_used INTEGER,
    disk_total INTEGER,
    disk_used INTEGER,
    net_rx INTEGER,
    net_tx INTEGER,
    docker_running INTEGER NOT NULL DEFAULT 0,
    docker_total INTEGER NOT NULL DEFAULT 0,
    awg_peers INTEGER NOT NULL DEFAULT 0,
    awg_online INTEGER NOT NULL DEFAULT 0,
    awg_rx INTEGER NOT NULL DEFAULT 0,
    awg_tx INTEGER NOT NULL DEFAULT 0,
    xray_clients INTEGER NOT NULL DEFAULT 0,
    services_json TEXT NOT NULL DEFAULT '{}',
    enforcer_json TEXT NOT NULL DEFAULT '{}',
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_server_history_server_ts
    ON server_history(server_id, ts);

CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ssh_host TEXT NOT NULL,
    ssh_port INTEGER NOT NULL DEFAULT 22,
    ssh_user TEXT NOT NULL,
    ssh_password TEXT NOT NULL DEFAULT '',
    container TEXT NOT NULL DEFAULT 'amnezia-awg2',
    client_endpoint_host TEXT,
    client_endpoint_port INTEGER,
    client_dns TEXT NOT NULL DEFAULT '1.1.1.1, 8.8.8.8',
    xray_container TEXT NOT NULL DEFAULT 'amnezia-xray',
    xray_client_endpoint_host TEXT,
    xray_client_endpoint_port INTEGER,
    detected_port INTEGER,
    server_public_key TEXT,
    subnet TEXT,
    last_status TEXT NOT NULL DEFAULT 'unknown',
    last_error TEXT,
    last_probe INTEGER,
    tracker_reachable INTEGER NOT NULL DEFAULT 0,
    last_seen INTEGER,
    tracker_error TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS managed_clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    name TEXT NOT NULL,
    allowed_ip TEXT,
    private_key TEXT NOT NULL,
    psk TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(server_id, client_id)
);
CREATE INDEX IF NOT EXISTS idx_managed_clients_server ON managed_clients(server_id);

CREATE TABLE IF NOT EXISTS server_services (
    server_id INTEGER NOT NULL,
    service TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (server_id, service)
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_key TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    progress INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '',
    error TEXT,
    created_at INTEGER NOT NULL,
    started_at INTEGER,
    finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_jobs_target ON jobs(target_type, target_key, status);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS panel_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    expires_at INTEGER,
    data_limit_bytes INTEGER NOT NULL DEFAULT 0,
    speed_limit_kbps INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS panel_user_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    server_id INTEGER NOT NULL,
    service TEXT NOT NULL,
    credential_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(user_id, server_id, service)
);
CREATE INDEX IF NOT EXISTS idx_panel_user_services_user ON panel_user_services(user_id);

CREATE TABLE IF NOT EXISTS cloudflare_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    api_token TEXT NOT NULL DEFAULT '',
    account_id TEXT NOT NULL DEFAULT '',
    worker_name TEXT NOT NULL DEFAULT '',
    worker_host TEXT NOT NULL DEFAULT '',
    worker_edge_ip TEXT NOT NULL DEFAULT '',
    ws_path TEXT NOT NULL DEFAULT '',
    origin_host TEXT NOT NULL DEFAULT '',
    origin_port INTEGER NOT NULL DEFAULT 8080,
    updated_at INTEGER NOT NULL DEFAULT 0
);
"""

_LOCKS: dict[int, threading.Lock] = {}


def _lock_for(server_id: int) -> threading.Lock:
    return _LOCKS.setdefault(server_id, threading.Lock())


class ManagementError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def init_management_db(db_path: str) -> None:
    conn = _connect(db_path)
    try:
        conn.executescript(MANAGEMENT_SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(servers)").fetchall()}
        migrations = {
            "xray_container": "ALTER TABLE servers ADD COLUMN xray_container TEXT NOT NULL DEFAULT 'amnezia-xray'",
            "xray_client_endpoint_host": "ALTER TABLE servers ADD COLUMN xray_client_endpoint_host TEXT",
            "xray_client_endpoint_port": "ALTER TABLE servers ADD COLUMN xray_client_endpoint_port INTEGER",
            "tracker_reachable": "ALTER TABLE servers ADD COLUMN tracker_reachable INTEGER NOT NULL DEFAULT 0",
            "last_seen": "ALTER TABLE servers ADD COLUMN last_seen INTEGER",
            "tracker_error": "ALTER TABLE servers ADD COLUMN tracker_error TEXT",
        }
        for name, sql in migrations.items():
            if name not in cols:
                conn.execute(sql)
        conn.execute("INSERT OR IGNORE INTO cloudflare_settings (id) VALUES (1)")
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM tower_meta").fetchall()}
        if meta.get("app_id") and meta["app_id"] != TOWER_APP_ID:
            raise ManagementError("This SQLite file is not an Amnezia Tower database", 409)
        conn.execute(
            "INSERT INTO tower_meta (key, value) VALUES ('app_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (TOWER_APP_ID,),
        )
        try:
            existing_version = int(meta.get("schema_version") or 0)
        except ValueError:
            existing_version = 0
        version = max(existing_version, TOWER_SCHEMA_VERSION)
        conn.execute(
            "INSERT INTO tower_meta (key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(version),),
        )
        conn.commit()
    finally:
        conn.close()


def _b64(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return base64.b64encode(data).decode("ascii")


def _run_ssh(server: dict[str, Any], script: str, timeout: int = 30) -> str:
    """Run a bash script over SSH using sshpass (password in SSHPASS env)."""
    host = str(server["ssh_host"])
    port = int(server["ssh_port"])
    user = str(server["ssh_user"])
    password = str(server.get("ssh_password") or "")
    env = os.environ.copy()
    env["SSHPASS"] = password
    cmd = [
        "sshpass", "-e", "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR",
        "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=2",
        "-p", str(port), f"{user}@{host}", "bash -s",
    ]
    try:
        proc = subprocess.run(
            cmd, input=script, text=True, capture_output=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired as exc:
        raise ManagementError(f"SSH timeout after {timeout}s") from exc
    except FileNotFoundError as exc:
        raise ManagementError("sshpass/ssh not available in the dashboard image") from exc
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or f"ssh failed with exit {proc.returncode}").strip()
        raise ManagementError(msg[-800:])
    return proc.stdout


def _header() -> str:
    return (
        "set -u\n"
        'if [ "$(id -u)" = "0" ]; then SUDO=""; '
        'elif sudo -n true 2>/dev/null; then SUDO="sudo -n "; '
        'else echo "AMNZ: need root or passwordless sudo" >&2; exit 99; fi\n'
        "C_NAME={container}\n"
    )


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


CONTAINER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
HOST_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,255}$")


def _validate_server_payload(data: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    name = str(data.get("name") or (existing or {}).get("name") or "").strip()
    ssh_host = str(data.get("ssh_host") or (existing or {}).get("ssh_host") or "").strip()
    ssh_user = str(data.get("ssh_user") or (existing or {}).get("ssh_user") or "").strip()
    ssh_password = data.get("ssh_password")
    if ssh_password is None:
        ssh_password = (existing or {}).get("ssh_password", "")
    ssh_password = str(ssh_password)
    ssh_port = int(data.get("ssh_port") or (existing or {}).get("ssh_port") or 22)
    container = str(data.get("container") or (existing or {}).get("container") or "amnezia-awg2").strip()
    client_endpoint_host = str(data.get("client_endpoint_host") or "").strip() or None
    if data.get("client_endpoint_host") is None and existing is not None:
        client_endpoint_host = existing.get("client_endpoint_host")
    client_endpoint_port_raw = data.get("client_endpoint_port")
    if client_endpoint_port_raw in (None, ""):
        client_endpoint_port = existing.get("client_endpoint_port") if existing is not None else None
    else:
        client_endpoint_port = int(client_endpoint_port_raw)
    client_dns = str(data.get("client_dns") or (existing or {}).get("client_dns") or "1.1.1.1, 8.8.8.8").strip()
    xray_container = str(data.get("xray_container") or (existing or {}).get("xray_container") or "amnezia-xray").strip()
    xray_endpoint_host = data.get("xray_client_endpoint_host")
    if xray_endpoint_host is None:
        xray_endpoint_host = (existing or {}).get("xray_client_endpoint_host")
    xray_endpoint_host = str(xray_endpoint_host or "").strip() or None
    xray_endpoint_port_raw = data.get("xray_client_endpoint_port")
    if xray_endpoint_port_raw in (None, ""):
        xray_endpoint_port = existing.get("xray_client_endpoint_port") if existing is not None else None
    else:
        xray_endpoint_port = int(xray_endpoint_port_raw)
    if not name:
        raise ManagementError("Server name is required")
    if not ssh_host or not HOST_RE.match(ssh_host):
        raise ManagementError("Valid SSH host is required")
    if not ssh_user:
        raise ManagementError("SSH user is required")
    if not ssh_password and not (existing and existing.get("ssh_password")):
        raise ManagementError("SSH password is required")
    if not (1 <= ssh_port <= 65535):
        raise ManagementError("SSH port must be 1-65535")
    if not CONTAINER_RE.match(container):
        raise ManagementError("Invalid container name")
    if not CONTAINER_RE.match(xray_container):
        raise ManagementError("Invalid Xray container name")
    if xray_endpoint_host and not HOST_RE.match(xray_endpoint_host):
        raise ManagementError("Invalid Xray client endpoint override host")
    if xray_endpoint_port is not None and not (1 <= int(xray_endpoint_port) <= 65535):
        raise ManagementError("Invalid Xray client endpoint override port")
    if client_endpoint_host and not HOST_RE.match(client_endpoint_host):
        raise ManagementError("Invalid client endpoint override host")
    if client_endpoint_port is not None and not (1 <= int(client_endpoint_port) <= 65535):
        raise ManagementError("Invalid client endpoint override port")
    if not client_dns or len(client_dns) > 120:
        raise ManagementError("Invalid client DNS value")
    return {
        "name": name,
        "ssh_host": ssh_host,
        "ssh_port": ssh_port,
        "ssh_user": ssh_user,
        "ssh_password": ssh_password,
        "container": container,
        "client_endpoint_host": client_endpoint_host,
        "client_endpoint_port": int(client_endpoint_port) if client_endpoint_port else None,
        "client_dns": client_dns,
        "xray_container": xray_container,
        "xray_client_endpoint_host": xray_endpoint_host,
        "xray_client_endpoint_port": int(xray_endpoint_port) if xray_endpoint_port else None,
    }




def _server_public(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    d.pop("ssh_password", None)
    d["has_password"] = bool(row["ssh_password"]) if not isinstance(row, dict) else bool(row.get("ssh_password"))
    d.setdefault("xray_container", "amnezia-xray")
    d.setdefault("xray_client_endpoint_host", None)
    d.setdefault("xray_client_endpoint_port", None)
    d.setdefault("tracker_reachable", 0)
    d.setdefault("last_seen", None)
    d.setdefault("tracker_error", None)
    return d


def _parse_marked_sections(out: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in out.splitlines():
        m = re.match(r"^::([A-Z_]+)::$", line.strip())
        if m:
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = m.group(1)
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    return sections


def _clean_host(value: Any) -> str:
    host = str(value or "").strip()
    if not host:
        return ""
    if "://" in host:
        parsed = urllib.parse.urlsplit(host)
        host = parsed.hostname or ""
    else:
        host = host.split("/", 1)[0]
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    host = host.split(":", 1)[0] if host.count(":") == 1 and ":" in host and not re.fullmatch(r"[0-9a-fA-F:]+", host) else host
    if host.startswith("[") and "]" in host:
        host = host[1:].split("]", 1)[0]
    return host.strip().lower()


def _first_server_row(db_path: str) -> dict[str, Any] | None:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM servers ORDER BY id LIMIT 1").fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def _subnet_info(address: str) -> tuple[str, int]:
    addr = (address or "10.8.1.0/24").strip()
    if "/" in addr:
        ip, prefix = addr.split("/", 1)
        try:
            return ip, int(prefix)
        except ValueError:
            return ip, 24
    return addr, 24


def _qcompress(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + zlib.compress(data, 8)


def _vpn_url(server_json: dict[str, Any]) -> str:
    raw = json.dumps(server_json, separators=(",", ":")).encode("utf-8")
    return "vpn://" + base64.urlsafe_b64encode(_qcompress(raw)).decode("ascii").rstrip("=")


def _qr_svg(text: str) -> str | None:
    try:
        proc = subprocess.run(
            ["qrencode", "-l", "L", "-t", "SVG", "-o", "-", "--", text],
            capture_output=True, timeout=10,
        )
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return "data:image/svg+xml;base64," + base64.b64encode(proc.stdout).decode("ascii")


QR_CHUNK_SIZE = 600


def _qr_payload_svgs(compressed: bytes) -> list[str]:
    """Build Amnezia-compatible chunked QR codes.

    QDataStream layout per chunk:
      qint16 magic (1984) | quint8 chunksCount | quint8 chunkId |
      quint32 chunkLength | chunk bytes
    The whole packet is base64url encoded without padding (what the scanner reads).
    """
    if not compressed:
        return []
    chunks = [compressed[i:i + QR_CHUNK_SIZE] for i in range(0, len(compressed), QR_CHUNK_SIZE)]
    count = len(chunks)
    if count > 255:
        return []
    qrs: list[str] = []
    for idx, chunk in enumerate(chunks):
        packet = struct.pack(">hBBI", 1984, count, idx, len(chunk)) + chunk
        text = base64.urlsafe_b64encode(packet).decode("ascii").rstrip("=")
        svg = _qr_svg(text)
        if svg:
            qrs.append(svg)
    return qrs


def _parse_clients_table(text: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text) if text.strip() else []
    except Exception:
        return []
    result: list[dict[str, Any]] = []
    items: list[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for cid, user in data.items():
            if isinstance(user, dict):
                items.append({"clientId": str(cid), **user})
    for item in items:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("clientId") or item.get("client_id") or "")
        if not cid:
            continue
        user = item.get("userData") if isinstance(item.get("userData"), dict) else item
        result.append({
            "clientId": cid,
            "name": str(user.get("clientName") or user.get("name") or ""),
            "allowed_ips": str(user.get("allowed_ips") or item.get("allowed_ips") or ""),
            "creationDate": str(user.get("creationDate") or user.get("creation_date") or ""),
            "dataReceived": str(user.get("dataReceived") or ""),
            "dataSent": str(user.get("dataSent") or ""),
            "latestHandshake": str(user.get("latestHandshake") or ""),
        })
    return result


def _serialize_clients_table(clients: list[dict[str, Any]]) -> str:
    """Serialize to Amnezia's server format (clientId + userData.clientName)."""
    out: list[dict[str, Any]] = []
    for c in clients:
        cid = str(c.get("clientId") or c.get("client_id") or "").strip()
        if not cid:
            continue
        user: dict[str, Any] = {}
        name = str(c.get("name") or c.get("clientName") or "").strip()
        if name:
            user["clientName"] = name
        if c.get("allowed_ips"):
            user["allowed_ips"] = c["allowed_ips"]
        if c.get("creationDate"):
            user["creationDate"] = c["creationDate"]
        if c.get("dataReceived"):
            user["dataReceived"] = c["dataReceived"]
        if c.get("dataSent"):
            user["dataSent"] = c["dataSent"]
        if c.get("latestHandshake"):
            user["latestHandshake"] = c["latestHandshake"]
        out.append({"clientId": cid, "userData": user})
    return json.dumps(out, indent=4)


# ---------------------------------------------------------------------------
# Per-server service config helpers
# ---------------------------------------------------------------------------


def _service_get_config(db_path: str, server_id: int, service: str,
                        default: dict[str, Any] | None = None) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT config_json FROM server_services WHERE server_id=? AND service=?",
            (server_id, service),
        ).fetchone()
    finally:
        conn.close()
    base = dict(default or {})
    if row is None:
        return base
    try:
        cfg = json.loads(row["config_json"] or "{}")
    except Exception:
        cfg = {}
    if isinstance(cfg, dict):
        base.update(cfg)
    return base


def _service_save_config(db_path: str, server_id: int, service: str,
                         config: dict[str, Any], enabled: bool | None = None) -> None:
    conn = _connect(db_path)
    try:
        conn.execute(
            """INSERT INTO server_services (server_id, service, enabled, config_json, updated_at)
               VALUES (?,?,?,?,?)
               ON CONFLICT(server_id, service) DO UPDATE SET
                 enabled=CASE WHEN ? IS NULL THEN enabled ELSE ? END,
                 config_json=excluded.config_json,
                 updated_at=excluded.updated_at""",
            (server_id, service, 1 if (enabled is None or enabled) else 0,
             json.dumps(config, separators=(",", ":")), int(time.time()),
             1 if enabled is None else (1 if enabled else 0),
             1 if enabled is None else (1 if enabled else 0)),
        )
        conn.commit()
    finally:
        conn.close()


def get_server(db_path: str, server_id: int) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM servers WHERE id=?", (server_id,)).fetchone()
        if row is None:
            raise ManagementError("Server not found", 404)
        return dict(row)
    finally:
        conn.close()


def _save_probe(db_path: str, server_id: int, status: str, error: str | None,
                detected_port: int | None = None, public_key: str | None = None,
                subnet: str | None = None) -> None:
    conn = _connect(db_path)
    try:
        conn.execute(
            """UPDATE servers SET last_status=?, last_error=?, last_probe=?,
               detected_port=COALESCE(?, detected_port),
               server_public_key=COALESCE(?, server_public_key),
               subnet=COALESCE(?, subnet)
               WHERE id=?""",
            (status, error, int(time.time()), detected_port, public_key, subnet, server_id),
        )
        conn.commit()
    finally:
        conn.close()
