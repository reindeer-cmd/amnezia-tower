"""SSH transport, validation, QR/config encoding and shared service config helpers.

Uses the system ssh/sshpass client inside the dashboard container.
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import secrets
import stat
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

from ..domain.constants import TOWER_APP_ID, TOWER_SCHEMA_VERSION
from ..domain.errors import AppError
from . import orm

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

_LOCKS: dict[int, threading.Lock] = {}


def _lock_for(server_id: int) -> threading.Lock:
    return _LOCKS.setdefault(server_id, threading.Lock())


def init_management_db(db_path: str) -> None:
    """Create/upgrade all tower tables using the SQLModel metadata."""
    orm.initialize_database(db_path)


def _b64(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return base64.b64encode(data).decode("ascii")


def _agent_socket() -> str | None:
    """Return a usable SSH agent socket path, if one is available."""
    candidates = [os.environ.get("SSH_AUTH_SOCK"), os.environ.get("SSH_AGENT_SOCKET")]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            if stat.S_ISSOCK(os.stat(candidate).st_mode):
                return candidate
        except OSError:
            continue
    return None


def _ssh_config_args() -> list[str]:
    """Use the user's SSH config only when it is safe for this process owner."""
    path = os.path.join(os.path.expanduser("~"), ".ssh", "config")
    try:
        st = os.stat(path)
    except OSError:
        return []
    if st.st_uid != os.geteuid() or (st.st_mode & 0o022):
        # Docker mounts host ~/.ssh read-only with host ownership, which
        # OpenSSH rejects as "Bad owner or permissions"; ignore that config.
        return ["-F", "/dev/null"]
    return []


def _run_ssh(server: dict[str, Any], script: str, timeout: int = 30) -> str:
    """Run a bash script over SSH using either a password or local SSH keys."""
    host = str(server["ssh_host"])
    port = int(server["ssh_port"])
    user = str(server["ssh_user"])
    auth = str(server.get("ssh_auth") or "password").strip().lower()
    env = os.environ.copy()
    common = [
        *_ssh_config_args(),
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR",
        "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=2",
        "-p", str(port), f"{user}@{host}", "bash -s",
    ]
    if auth == "key":
        env.pop("SSHPASS", None)
        agent = _agent_socket()
        if agent:
            env["SSH_AUTH_SOCK"] = agent
        else:
            env.pop("SSH_AUTH_SOCK", None)
        cmd = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "PreferredAuthentications=publickey",
            "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no",
            *common,
        ]
    else:
        env["SSHPASS"] = str(server.get("ssh_password") or "")
        cmd = ["sshpass", "-e", "ssh", *common]
    try:
        proc = subprocess.run(
            cmd, input=script, text=True, capture_output=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired as exc:
        raise AppError(f"SSH timeout after {timeout}s") from exc
    except FileNotFoundError as exc:
        raise AppError("sshpass/ssh not available in the dashboard image") from exc
    if proc.returncode != 0:
        raw = (proc.stderr or proc.stdout or f"ssh failed with exit {proc.returncode}").strip()
        msg = raw[-800:]
        if auth == "key" and (
            "permission denied" in raw.lower() or "publickey" in raw.lower()
        ):
            msg += (
                "\nSSH key authentication failed. The tower uses local system keys "
                "(~/.ssh, mounted read-only in Docker) and a forwarded SSH agent if available. "
                "Make sure a key accepted by the server is present."
            )
        raise AppError(msg)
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
    ssh_auth_raw = data.get("ssh_auth")
    if ssh_auth_raw is None:
        ssh_auth_raw = (existing or {}).get("ssh_auth") or "password"
    ssh_auth = str(ssh_auth_raw).strip().lower()
    if ssh_auth not in ("password", "key"):
        raise AppError("Invalid SSH authentication method")
    if ssh_auth == "key":
        ssh_password = ""
    else:
        existing_auth = str((existing or {}).get("ssh_auth") or "password").strip().lower()
        ssh_password_raw = data.get("ssh_password")
        if ssh_password_raw in (None, ""):
            ssh_password = str((existing or {}).get("ssh_password") or "") if existing_auth == "password" else ""
        else:
            ssh_password = str(ssh_password_raw)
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
        raise AppError("Server name is required")
    if not ssh_host or not HOST_RE.match(ssh_host):
        raise AppError("Valid SSH host is required")
    if not ssh_user:
        raise AppError("SSH user is required")
    if ssh_auth == "password" and not ssh_password:
        raise AppError("SSH password is required for password authentication")
    if not (1 <= ssh_port <= 65535):
        raise AppError("SSH port must be 1-65535")
    if not CONTAINER_RE.match(container):
        raise AppError("Invalid container name")
    if not CONTAINER_RE.match(xray_container):
        raise AppError("Invalid Xray container name")
    if xray_endpoint_host and not HOST_RE.match(xray_endpoint_host):
        raise AppError("Invalid Xray client endpoint override host")
    if xray_endpoint_port is not None and not (1 <= int(xray_endpoint_port) <= 65535):
        raise AppError("Invalid Xray client endpoint override port")
    if client_endpoint_host and not HOST_RE.match(client_endpoint_host):
        raise AppError("Invalid client endpoint override host")
    if client_endpoint_port is not None and not (1 <= int(client_endpoint_port) <= 65535):
        raise AppError("Invalid client endpoint override port")
    if not client_dns or len(client_dns) > 120:
        raise AppError("Invalid client DNS value")
    return {
        "name": name,
        "ssh_host": ssh_host,
        "ssh_port": ssh_port,
        "ssh_user": ssh_user,
        "ssh_auth": ssh_auth,
        "ssh_password": ssh_password,
        "container": container,
        "client_endpoint_host": client_endpoint_host,
        "client_endpoint_port": int(client_endpoint_port) if client_endpoint_port else None,
        "client_dns": client_dns,
        "xray_container": xray_container,
        "xray_client_endpoint_host": xray_endpoint_host,
        "xray_client_endpoint_port": int(xray_endpoint_port) if xray_endpoint_port else None,
    }




def _server_public(row: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    d.pop("ssh_password", None)
    d["ssh_auth"] = row.get("ssh_auth") or "password"
    d["has_password"] = bool(row.get("ssh_password")) and d["ssh_auth"] == "password"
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
    from sqlmodel import select
    with orm.session_scope(db_path) as session:
        server = session.exec(select(orm.Server).order_by(orm.Server.id).limit(1)).first()
        return orm.row_dict(server)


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
    from sqlmodel import select
    base = dict(default or {})
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ServerService).where(
                orm.ServerService.server_id == int(server_id),
                orm.ServerService.service == service,
            )
        ).first()
        if row is None:
            return base
        try:
            cfg = json.loads(row.config_json or "{}")
        except Exception:
            cfg = {}
    if isinstance(cfg, dict):
        base.update(cfg)
    return base


def _service_save_config(db_path: str, server_id: int, service: str,
                         config: dict[str, Any], enabled: bool | None = None) -> None:
    from sqlmodel import select
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ServerService).where(
                orm.ServerService.server_id == int(server_id),
                orm.ServerService.service == service,
            )
        ).first()
        now = int(time.time())
        if row is None:
            row = orm.ServerService(
                server_id=int(server_id),
                service=service,
                enabled=1 if (enabled is None or enabled) else 0,
                config_json=json.dumps(config, separators=(",", ":")),
                updated_at=now,
            )
            session.add(row)
        else:
            if enabled is not None:
                row.enabled = 1 if enabled else 0
            row.config_json = json.dumps(config, separators=(",", ":"))
            row.updated_at = now
            session.add(row)
        session.commit()


def get_server(db_path: str, server_id: int) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        server = session.get(orm.Server, int(server_id))
        if server is None:
            raise AppError("Server not found", 404)
        result = orm.row_dict(server)
        assert result is not None
        return result


def _save_probe(db_path: str, server_id: int, status: str, error: str | None,
                detected_port: int | None = None, public_key: str | None = None,
                subnet: str | None = None) -> None:
    with orm.session_scope(db_path) as session:
        server = session.get(orm.Server, int(server_id))
        if server is None:
            return
        server.last_status = status
        server.last_error = error
        server.last_probe = int(time.time())
        if detected_port is not None:
            server.detected_port = detected_port
        if public_key is not None:
            server.server_public_key = public_key
        if subnet is not None:
            server.subnet = subnet
        session.add(server)
        session.commit()
