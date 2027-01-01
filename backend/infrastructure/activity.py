"""Legacy activity collector, AWG dump parsing, overview and Prometheus metrics.

This is the infrastructure/activity adapter. Pure parsing helpers live here so
existing compatibility imports continue to work; worker orchestration lives in
``backend.application.activity`` and FastAPI routes live in
``backend.api.routers.activity``.
"""
from __future__ import annotations

import base64
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import delete, func
from sqlmodel import select

from . import core as _core
from . import orm
from . import servers as _servers
from .config import LegacyConfig as Config

LOG = logging.getLogger("amnezia.activity")
_REMOTE_MON_CACHE: dict[str, Any] = {"ts": 0.0, "clients_text": ""}
_REMOTE_MON_LOCK = threading.Lock()

ONLINE_WINDOW_DEFAULT = 300  # seconds, same as amneziawg-exporter
DAY = 86400
MONTH = 30 * DAY
RANGES: dict[str, tuple[int, int]] = {
    "1h": (3600, 60),
    "6h": (6 * 3600, 300),
    "24h": (DAY, 900),
    "7d": (7 * DAY, 3600),
    "30d": (30 * DAY, 6 * 3600),
}
RANGE_ALIASES = {
    "1h": "1h",
    "6h": "6h",
    "24h": "24h",
    "7d": "7d",
    "30d": "30d",
    "30d": "30d",
}

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def load_clients(path: str | None) -> list[dict[str, Any]]:
    """Load optional peer aliases from a JSON file."""
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Failed to parse clients file %s: %s", p, exc)
        return []
    if isinstance(data, dict):
        data = data.get("clients", [])
    if not isinstance(data, list):
        return []
    clients: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        clients.append(
            {
                "name": name,
                "public_key": str(item.get("public_key") or "").strip(),
                "allowed_ip": str(item.get("allowed_ip") or "").strip(),
            }
        )
    return clients


def normalize_ip(value: str | None) -> str | None:
    if not value:
        return value
    v = value.strip()
    for suffix in ("/32", "/128"):
        if v.endswith(suffix):
            return v[: -len(suffix)]
    return v


def resolve_alias(public_key: str, allowed_ip: str | None, clients: Iterable[dict[str, Any]]) -> str | None:
    """Find a friendly name for a peer by exact/prefixed public key or allowed IP."""
    clients = list(clients)
    for client in clients:
        pk = client.get("public_key") or ""
        if pk and (public_key == pk or (len(pk) >= 8 and public_key.startswith(pk))):
            return client.get("name")
    normalized_ip = normalize_ip(allowed_ip)
    for client in clients:
        ip = client.get("allowed_ip") or ""
        if ip and normalize_ip(ip) == normalized_ip:
            return client.get("name")
    return None


def parse_clients_table(text: str) -> list[dict[str, Any]]:
    """Parse Amnezia's server-side clientsTable JSON into name mappings.

    Current format is an array of clients:
      [{"clientId": "<public key / UUID>",
        "userData": {"clientName": "Alice", "allowed_ips": "10.8.1.2/32"}}]
    Legacy installations used an object keyed by clientId with userData values.
    """
    try:
        data = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Failed to parse clientsTable: %s", exc)
        return []
    if isinstance(data, dict):
        if "clientId" in data or "userData" in data:
            data = [data]
        else:
            data = [
                {"clientId": client_id, "userData": user_data}
                for client_id, user_data in data.items()
                if isinstance(user_data, dict)
            ]
    if not isinstance(data, list):
        return []
    entries: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        user_data = item.get("userData") if isinstance(item.get("userData"), dict) else {}
        name = str(
            user_data.get("clientName")
            or item.get("clientName")
            or item.get("name")
            or ""
        ).strip()
        if not name:
            continue
        allowed = str(
            user_data.get("allowed_ips")
            or user_data.get("allowed_ip")
            or item.get("allowed_ips")
            or item.get("allowed_ip")
            or ""
        ).strip()
        allowed_ip = None
        if allowed and allowed != "(none)":
            allowed_ip = normalize_ip(allowed.split(",")[0].strip()) or None
        client_id = str(item.get("clientId") or item.get("client_id") or "").strip()
        entries.append({"name": name, "public_key": client_id, "allowed_ip": allowed_ip})
    return entries


def resolve_peer_name(
    public_key: str,
    allowed_ip: str | None,
    clients: Iterable[dict[str, Any]],
    server_clients: Iterable[dict[str, Any]] | None = None,
) -> tuple[str | None, str]:
    """Resolve a peer name and its source.

    Priority: clients.json override > Amnezia clientsTable name > fallback.
    """
    override = resolve_alias(public_key, allowed_ip, clients)
    if override:
        return override, "clients.json"
    if server_clients:
        server_name = resolve_alias(public_key, allowed_ip, server_clients)
        if server_name:
            return server_name, "amnezia"
    return None, "fallback"


# ---------------------------------------------------------------------------
# Database helpers (SQLModel ORM)
# ---------------------------------------------------------------------------


def connect(db_path: str):
    """Return an ORM session for the activity database."""
    return orm.session_for(db_path)


def init_db(db_path: str) -> None:
    orm.initialize_database(db_path)


# ---------------------------------------------------------------------------
# AWG dump parsing and collection
# ---------------------------------------------------------------------------


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    v = value.strip()
    if not v or v == "(none)":
        return None
    return v


def parse_awg_dump(text: str) -> dict[str, list[dict[str, Any]]]:
    """Parse `awg show all dump` / `wg show all dump` output.

    Format (tab separated):
      interface: <iface> <private-key> <public-key> <listen-port> <cfg...>   (>9 fields)
      peer:      <iface> <public-key> <psk> <endpoint> <allowed-ips> <handshake> <rx> <tx> <keepalive>
    """
    interfaces: list[dict[str, Any]] = []
    peers: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            parts = line.split()
        if len(parts) > 9:
            interfaces.append(
                {
                    "interface": parts[0],
                    "public_key": parts[2],
                    "listen_port": to_int(parts[3]),
                }
            )
        elif len(parts) >= 9:
            allowed_ips = parts[4].strip()
            allowed_first = None
            if allowed_ips and allowed_ips != "(none)":
                allowed_first = normalize_ip(allowed_ips.split(",")[0].strip()) or None
            peers.append(
                {
                    "interface": parts[0],
                    "public_key": parts[1],
                    "endpoint": clean_optional(parts[3]),
                    "allowed_ips": allowed_ips,
                    "allowed_ip": allowed_first,
                    "latest_handshake": to_int(parts[5]),
                    "rx": to_int(parts[6]),
                    "tx": to_int(parts[7]),
                    "keepalive": parts[8],
                }
            )
    return {"interfaces": interfaces, "peers": peers}


def record_failure(session, now: int, error: str) -> None:
    last = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
    if last is not None:
        online = last.online
        online_max = last.online_max
        active_24h = last.active_24h
        active_30d = last.active_30d
        total_peers = last.total_peers
        rx_total = last.rx_total
        tx_total = last.tx_total
        dt = max(1, now - int(last.ts))
    else:
        online = online_max = active_24h = active_30d = total_peers = rx_total = tx_total = 0
        dt = 0
    session.merge(orm.Snapshot(
        ts=int(now), online=online, online_max=online_max,
        active_24h=active_24h, active_30d=active_30d,
        total_peers=total_peers, rx_total=rx_total, tx_total=tx_total,
        rx_delta=0, tx_delta=0, dt=dt, status=0, error=error[:500],
    ))
    session.commit()


def scrape_once(
    session,
    now: int,
    results: list[dict[str, Any]],
    clients: Iterable[dict[str, Any]],
    online_window: int = ONLINE_WINDOW_DEFAULT,
    retention_days: int | None = None,
    server_clients: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Process one collection cycle.

    `results` is a list of `{"container": name, "dump": text | None, "error": str | None}`.
    """
    clients = list(clients)
    server_clients = list(server_clients or [])
    prev_snap = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
    dt = max(1, now - int(prev_snap.ts)) if prev_snap is not None else 0
    prev_rows = {row.public_key: row for row in session.exec(select(orm.Peer)).all()}

    online_count = active_24h = active_30d = 0
    rx_total = tx_total = rx_delta_total = tx_delta_total = 0
    seen_by_container: dict[str, set[str]] = {}
    parsed_any = False
    errors: list[str] = []

    for result in results:
        container = result.get("container") or "awg"
        dump = result.get("dump")
        if dump is None:
            errors.append(f"{container}: {result.get('error') or 'collection failed'}")
            continue
        parsed_any = True
        parsed = parse_awg_dump(dump)
        seen = seen_by_container.setdefault(container, set())
        for peer in parsed["peers"]:
            key = peer["public_key"]
            seen.add(key)
            prev = prev_rows.get(key)
            prev_rx = int(prev.last_rx) if prev is not None else peer["rx"]
            prev_tx = int(prev.last_tx) if prev is not None else peer["tx"]
            rx_delta = peer["rx"] - prev_rx if prev is not None and peer["rx"] >= prev_rx else 0
            tx_delta = peer["tx"] - prev_tx if prev is not None and peer["tx"] >= prev_tx else 0

            handshake = peer["latest_handshake"]
            prev_active = int(prev.last_active or 0) if prev is not None else 0
            last_active = max(prev_active, handshake)
            # Fallback for AWG builds that do not populate latest_handshake: count
            # transfer counter growth as peer activity.
            if rx_delta > 0 or tx_delta > 0:
                last_active = max(last_active, now)
            handshake_recent = handshake > 0 and (now - handshake) <= online_window
            traffic_recent = last_active > 0 and (now - last_active) <= online_window
            online_flag = 1 if (handshake_recent or traffic_recent) else 0
            was_online = int(prev.online) if prev is not None else 0
            alias, name_source = resolve_peer_name(key, peer["allowed_ip"], clients, server_clients)

            if online_flag:
                online_count += 1
            if last_active > 0 and (now - last_active) <= DAY:
                active_24h += 1
            if last_active > 0 and (now - last_active) <= MONTH:
                active_30d += 1
            rx_total += peer["rx"]  # server rx = client upload
            tx_total += peer["tx"]  # server tx = client download
            rx_delta_total += rx_delta
            tx_delta_total += tx_delta

            if online_flag and not was_online:
                session.add(orm.Event(
                    ts=now, public_key=key, type="connect",
                    endpoint=peer["endpoint"], allowed_ip=peer["allowed_ip"],
                ))
            elif was_online and not online_flag:
                endpoint = peer["endpoint"] or (prev.endpoint if prev is not None else None)
                session.add(orm.Event(
                    ts=now, public_key=key, type="disconnect",
                    endpoint=endpoint, allowed_ip=peer["allowed_ip"],
                ))

            if prev is None:
                peer_row = orm.Peer(
                    public_key=key, container=container, interface=peer["interface"],
                    allowed_ip=peer["allowed_ip"], endpoint=peer["endpoint"],
                    first_seen=now, last_seen=now, last_handshake=handshake,
                    last_active=last_active, last_rx=peer["rx"], last_tx=peer["tx"],
                    online=online_flag, alias=alias, name_source=name_source, present=1,
                )
            else:
                peer_row = prev
                peer_row.container = container
                peer_row.interface = peer["interface"]
                peer_row.allowed_ip = peer["allowed_ip"]
                peer_row.endpoint = peer["endpoint"]
                peer_row.last_seen = now
                peer_row.last_handshake = handshake
                peer_row.last_active = last_active
                peer_row.last_rx = peer["rx"]
                peer_row.last_tx = peer["tx"]
                peer_row.online = online_flag
                peer_row.alias = alias
                peer_row.name_source = name_source
                peer_row.present = 1
            session.add(peer_row)
            prev_rows[key] = peer_row

            session.merge(orm.Sample(
                ts=now, public_key=key, container=container, interface=peer["interface"],
                rx=peer["rx"], tx=peer["tx"], handshake=handshake, online=online_flag,
                endpoint=peer["endpoint"], rx_delta=rx_delta, tx_delta=tx_delta,
                dt=dt if prev is not None else 0,
            ))

    if parsed_any:
        # Peers that disappeared from a successfully scraped container are no longer present.
        for container, seen in seen_by_container.items():
            rows = session.exec(
                select(orm.Peer).where(orm.Peer.container == container, orm.Peer.present == 1)
            ).all()
            for row in rows:
                if row.public_key in seen:
                    continue
                if int(row.online):
                    session.add(orm.Event(
                        ts=now, public_key=row.public_key, type="disconnect",
                        endpoint=row.endpoint, allowed_ip=row.allowed_ip,
                    ))
                row.present = 0
                row.online = 0
                session.add(row)
        session.merge(orm.Snapshot(
            ts=now, online=online_count, online_max=online_count,
            active_24h=active_24h, active_30d=active_30d,
            total_peers=sum(len(seen) for seen in seen_by_container.values()),
            rx_total=rx_total, tx_total=tx_total,
            rx_delta=rx_delta_total, tx_delta=tx_delta_total,
            dt=dt, status=1, error=None,
        ))
    else:
        last = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
        if last is not None:
            session.merge(orm.Snapshot(
                ts=now, online=last.online, online_max=last.online_max,
                active_24h=last.active_24h, active_30d=last.active_30d,
                total_peers=last.total_peers, rx_total=last.rx_total, tx_total=last.tx_total,
                rx_delta=0, tx_delta=0, dt=dt, status=0, error="; ".join(errors)[:500],
            ))

    if retention_days:
        cutoff = now - retention_days * DAY
        session.execute(delete(orm.Sample).where(orm.Sample.ts < cutoff))
        session.execute(delete(orm.Snapshot).where(orm.Snapshot.ts < cutoff))
        session.execute(delete(orm.Event).where(orm.Event.ts < cutoff))
    session.commit()
    return {
        "status": 1 if parsed_any else 0,
        "online": online_count,
        "active_24h": active_24h,
        "active_30d": active_30d,
        "total_peers": sum(len(seen) for seen in seen_by_container.values()) if parsed_any else 0,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Docker API exec (local Docker socket fallback)
# ---------------------------------------------------------------------------


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 15) -> None:
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:  # type: ignore[override]
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        self.sock = sock


def docker_api(
    socket_path: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: float = 15,
) -> tuple[int, bytes]:
    conn = UnixHTTPConnection(socket_path, timeout=timeout)
    try:
        headers = {"Host": "localhost"}
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, raw
    finally:
        conn.close()


def demux_docker_stream(data: bytes) -> str:
    """Decode Docker's multiplexed raw stream (8-byte header per frame)."""
    if not data:
        return ""
    if not (len(data) >= 8 and data[0] in (0, 1, 2) and data[1:4] == b"\x00\x00\x00"):
        return data.decode("utf-8", "replace")
    chunks: list[bytes] = []
    i = 0
    while i + 8 <= len(data):
        size = int.from_bytes(data[i + 4 : i + 8], "big")
        start = i + 8
        end = start + size
        if end > len(data):
            end = len(data)
        chunks.append(data[start:end])
        i = start + size
    return b"".join(chunks).decode("utf-8", "replace")


def docker_exec_awg(socket_path: str, container: str, cmd: list[str]) -> str:
    container_ref = urllib.parse.quote(container, safe="")
    status, raw = docker_api(socket_path, "GET", f"/containers/{container_ref}/json")
    if status != 200:
        raise RuntimeError(f"container '{container}' not found (HTTP {status})")
    container_id = json.loads(raw)["Id"]

    status, raw = docker_api(
        socket_path,
        "POST",
        f"/containers/{container_id}/exec",
        {"AttachStdout": True, "AttachStderr": True, "Cmd": cmd, "Tty": False},
    )
    if status not in (200, 201):
        raise RuntimeError(f"exec create failed (HTTP {status}): {raw[:200]!r}")
    exec_id = json.loads(raw)["Id"]

    status, raw = docker_api(
        socket_path,
        "POST",
        f"/exec/{exec_id}/start",
        {"Detach": False, "Tty": False},
        timeout=20,
    )
    if status != 200:
        raise RuntimeError(f"exec start failed (HTTP {status}): {raw[:200]!r}")
    output = demux_docker_stream(raw)

    exit_code = 0
    try:
        status, raw = docker_api(socket_path, "GET", f"/exec/{exec_id}/json")
        if status == 200:
            exit_code = int(json.loads(raw).get("ExitCode") or 0)
    except Exception:  # noqa: BLE001
        pass
    if exit_code != 0:
        raise RuntimeError(f"command failed (exit {exit_code}): {output.strip()[:300]}")
    return output


def collect_all(cfg: Config) -> list[dict[str, Any]]:
    """Collect `awg show all dump` from all configured containers."""
    if cfg.dump_command:
        name = cfg.containers[0] if cfg.containers else "awg"
        try:
            proc = subprocess.run(
                cfg.dump_command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
                return [{"container": name, "dump": None, "error": err[:300]}]
            return [{"container": name, "dump": proc.stdout, "error": None}]
        except Exception as exc:  # noqa: BLE001
            return [{"container": name, "dump": None, "error": str(exc)}]

    # Prefer the first configured SSH server when the dashboard runs locally.
    try:
        remote = _servers.collect_remote_monitor(cfg.db_path)
        if remote is not None:
            with _REMOTE_MON_LOCK:
                _REMOTE_MON_CACHE["ts"] = time.time()
                _REMOTE_MON_CACHE["clients_text"] = remote.get("clients_text") or ""
            if remote.get("error"):
                return [{"container": remote.get("container") or cfg.containers[0],
                         "dump": None, "error": remote["error"]}]
            return [{"container": remote.get("container") or cfg.containers[0],
                     "dump": remote.get("dump"), "error": None}]
    except Exception as exc:  # noqa: BLE001
        LOG.debug("remote monitor failed: %s", exc)
        if _servers.has_servers(cfg.db_path):
            return [{"container": cfg.containers[0], "dump": None, "error": str(exc)}]

    results: list[dict[str, Any]] = []
    for container in cfg.containers:
        try:
            dump = docker_exec_awg(cfg.docker_socket, container, ["awg", "show", "all", "dump"])
            results.append({"container": container, "dump": dump, "error": None})
        except Exception as exc:  # noqa: BLE001
            results.append({"container": container, "dump": None, "error": str(exc)})
    return results


def container_clients_path(container: str) -> str:
    """Return the in-container path of Amnezia's clientsTable file."""
    name = (container or "").strip().lower()
    if name.startswith("amnezia-"):
        name = name[len("amnezia-") :]
    if name.startswith("awg") or name == "wg":
        folder = "awg"
    elif name.startswith("wireguard"):
        folder = "wireguard"
    elif name.startswith("openvpn"):
        folder = "openvpn"
    elif name.startswith("xray"):
        folder = "xray"
    else:
        folder = name or "awg"
    return f"/opt/amnezia/{folder}/clientsTable"


def collect_server_clients(cfg: Config) -> list[dict[str, Any]]:
    """Best-effort load of client names from Amnezia's clientsTable.

    Uses AWG_CLIENTS_COMMAND when configured, otherwise reads clientsTable via
    the Docker API from each configured container. Never raises; returns [] when
    names are unavailable so scraping continues with fallback names.
    """
    if cfg.clients_command:
        try:
            proc = subprocess.run(
                cfg.clients_command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.debug("clients command failed: %s", exc)
            return []
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            LOG.debug("clients command failed: %s", err[:200])
            return []
        return parse_clients_table(proc.stdout)

    # Local dashboard polling a remote server over SSH.
    if _servers.has_servers(cfg.db_path):
        with _REMOTE_MON_LOCK:
            cached = _REMOTE_MON_CACHE.get("clients_text") or ""
            fresh = (time.time() - float(_REMOTE_MON_CACHE.get("ts") or 0)) < 60
        if fresh and cached:
            return parse_clients_table(cached)
        try:
            remote = _servers.collect_remote_monitor(cfg.db_path)
            if remote is not None:
                text = remote.get("clients_text") or ""
                with _REMOTE_MON_LOCK:
                    _REMOTE_MON_CACHE["ts"] = time.time()
                    _REMOTE_MON_CACHE["clients_text"] = text
                return parse_clients_table(text)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("remote clientsTable failed: %s", exc)

    entries: list[dict[str, Any]] = []
    for container in cfg.containers:
        path = cfg.clients_path or container_clients_path(container)
        try:
            text = docker_exec_awg(cfg.docker_socket, container, ["cat", path])
        except Exception as exc:  # noqa: BLE001
            LOG.debug("clientsTable unavailable for %s (%s): %s", container, path, exc)
            continue
        entries.extend(parse_clients_table(text))
    return entries


# ---------------------------------------------------------------------------
# Overview API and Prometheus metrics
# ---------------------------------------------------------------------------


def fmt_bytes(value: float) -> str:
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    v = float(value)
    for unit in units:
        if abs(v) < 1024 or unit == units[-1]:
            return f"{v:.0f} {unit}" if unit == "B" else f"{v:.1f} {unit}"
        v /= 1024.0
    return f"{v:.1f} TiB"


def peer_display_name(alias: str | None, allowed_ip: str | None, public_key: str) -> str:
    if alias:
        return alias
    if allowed_ip:
        return f"Peer {allowed_ip}"
    return f"Peer {public_key[:8]}"


def bucket_series(session, start: int, now: int, bucket: int) -> tuple[list[int], list[dict[str, Any]]]:
    first_bucket = (start // bucket) * bucket
    last_bucket = (now // bucket) * bucket
    buckets = list(range(first_bucket, last_bucket + bucket, bucket))
    bucket_col = ((orm.Snapshot.ts / bucket) * bucket).label("b")
    stmt = (
        select(
            bucket_col,
            func.avg(orm.Snapshot.online).label("online_avg"),
            func.max(orm.Snapshot.online).label("online_max"),
            func.sum(orm.Snapshot.rx_delta).label("up_bytes"),
            func.sum(orm.Snapshot.tx_delta).label("down_bytes"),
            func.count().label("n"),
        )
        .where(orm.Snapshot.status == 1, orm.Snapshot.ts >= start)
        .group_by(bucket_col)
        .order_by(bucket_col)
    )
    rows = session.execute(stmt).all()
    result = []
    for r in rows:
        result.append({
            "b": r.b,
            "online_avg": r.online_avg,
            "online_max": r.online_max,
            "up_bytes": r.up_bytes,
            "down_bytes": r.down_bytes,
            "n": r.n,
        })
    return buckets, result


def build_overview(
    db_path: str,
    range_key: str = "24h",
    online_window: int = ONLINE_WINDOW_DEFAULT,
    server_name: str = "Amnezia VPN",
    containers: list[str] | None = None,
) -> dict[str, Any]:
    range_key = RANGE_ALIASES.get(range_key, "24h")
    range_secs, bucket = RANGES[range_key]
    now = int(time.time())
    start = now - range_secs
    with orm.session_scope(db_path) as session:
        last = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
        first_snap = session.exec(select(func.min(orm.Snapshot.ts))).one()

        buckets, snap_rows = bucket_series(session, start, now, bucket)
        row_by_bucket = {int(r["b"]): r for r in snap_rows}
        online_series: list[float | None] = []
        download_series: list[float | None] = []
        upload_series: list[float | None] = []
        for b in buckets:
            r = row_by_bucket.get(b)
            if r is None:
                online_series.append(None)
                download_series.append(None)
                upload_series.append(None)
            else:
                online_series.append(round(float(r["online_avg"] or 0), 2))
                download_series.append(round(float(r["down_bytes"] or 0) / bucket, 1))
                upload_series.append(round(float(r["up_bytes"] or 0) / bucket, 1))

        peer_rows = session.exec(
            select(orm.Peer)
            .where(orm.Peer.present == 1)
            .order_by(
                orm.Peer.online.desc(),
                orm.Peer.last_handshake.desc(),
                orm.Peer.allowed_ip.asc(),
                orm.Peer.public_key.asc(),
            )
        ).all()

        # Per-peer traffic series for sparklines (aligned with `buckets`).
        bucket_col = ((orm.Sample.ts / bucket) * bucket).label("b")
        traffic_stmt = (
            select(
                orm.Sample.public_key,
                bucket_col,
                func.sum(orm.Sample.rx_delta + orm.Sample.tx_delta).label("bytes"),
            )
            .where(orm.Sample.ts >= start)
            .group_by(orm.Sample.public_key, bucket_col)
            .order_by(bucket_col)
        )
        traffic_rows = session.execute(traffic_stmt).all()
        peer_traffic: dict[str, dict[int, int]] = {}
        for r in traffic_rows:
            peer_traffic.setdefault(r.public_key, {})[int(r.b)] = int(r.bytes or 0)

        peers: list[dict[str, Any]] = []
        download_total = upload_total = 0
        for row in peer_rows:
            key = row.public_key
            sample = session.exec(
                select(orm.Sample)
                .where(orm.Sample.public_key == key)
                .order_by(orm.Sample.ts.desc())
                .limit(1)
            ).first()
            if sample is not None and int(sample.dt) > 0:
                down_rate = float(sample.tx_delta) / int(sample.dt)
                up_rate = float(sample.rx_delta) / int(sample.dt)
            else:
                down_rate = up_rate = 0.0
            download_total += int(row.last_tx or 0)
            upload_total += int(row.last_rx or 0)
            ptraffic = peer_traffic.get(key, {})
            sparkline = [ptraffic.get(b, 0) for b in buckets]
            peers.append(
                {
                    "id": key[:12],
                    "name": peer_display_name(row.alias, row.allowed_ip, key),
                    "alias": row.alias,
                    "name_source": row.name_source
                    or ("clients.json" if row.alias else "fallback"),
                    "ip": row.allowed_ip or "—",
                    "container": row.container,
                    "interface": row.interface,
                    "endpoint": row.endpoint,
                    "online": bool(int(row.online or 0)),
                    "last_handshake": int(row.last_handshake or 0),
                    "last_active": int(row.last_active or 0),
                    "last_seen": int(row.last_seen or 0),
                    "download_total": int(row.last_tx or 0),
                    "upload_total": int(row.last_rx or 0),
                    "download_rate": round(down_rate, 1),
                    "upload_rate": round(up_rate, 1),
                    "sparkline": sparkline,
                }
            )

        events_rows = session.exec(
            select(orm.Event).order_by(orm.Event.ts.desc(), orm.Event.id.desc()).limit(30)
        ).all()
        events: list[dict[str, Any]] = []
        for ev in events_rows:
            prow = session.get(orm.Peer, ev.public_key)
            alias = prow.alias if prow is not None else None
            ip = (prow.allowed_ip if prow is not None else None) or ev.allowed_ip
            events.append(
                {
                    "ts": int(ev.ts),
                    "type": ev.type,
                    "name": peer_display_name(alias, ip, ev.public_key),
                    "ip": ip or "—",
                    "endpoint": ev.endpoint,
                }
            )

        lt = time.localtime(now)
        month_start = int(time.mktime((lt.tm_year, lt.tm_mon, 1, 0, 0, 0, 0, 0, -1)))
        mau_abs = session.exec(
            select(func.count()).select_from(orm.Peer).where(
                orm.Peer.present == 1, orm.Peer.last_handshake >= month_start
            )
        ).one()

        online = int(last.online) if last is not None else 0
        active_24h = int(last.active_24h) if last is not None else 0
        active_30d = int(last.active_30d) if last is not None else 0
        total_peers = int(last.total_peers) if last is not None else 0
        status = int(last.status) if last is not None else 0
        last_scrape = int(last.ts) if last is not None else 0
        error = last.error if last is not None else None
        if last is not None and int(last.status) == 1 and int(last.dt) > 0:
            down_rate_now = float(last.tx_delta) / int(last.dt)
            up_rate_now = float(last.rx_delta) / int(last.dt)
        else:
            down_rate_now = up_rate_now = 0.0

        return {
            "server": {
                "name": server_name,
                "containers": containers or sorted({p["container"] for p in peers if p.get("container")}),
                "status": status,
                "last_scrape": last_scrape,
                "error": error,
                "online_window": online_window,
                "collected_since": int(first_snap) if first_snap else None,
                "now": now,
            },
            "range": {"key": range_key, "seconds": range_secs, "bucket": bucket},
            "summary": {
                "online": online,
                "active_24h": active_24h,
                "active_30d": active_30d,
                "total_peers": total_peers,
                "mau_abs": int(mau_abs or 0),
                "download_total": download_total,
                "upload_total": upload_total,
                "download_rate": round(down_rate_now, 1),
                "upload_rate": round(up_rate_now, 1),
            },
            "series": {
                "timestamps": buckets,
                "online": online_series,
                "download_rate": download_series,
                "upload_rate": upload_series,
            },
            "peers": peers,
            "events": events,
        }


def prom_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def build_metrics(
    db_path: str,
    online_window: int = ONLINE_WINDOW_DEFAULT,
    server_name: str = "Amnezia VPN",
) -> str:
    overview = build_overview(db_path, "24h", online_window, server_name)
    summary = overview["summary"]
    server = overview["server"]
    label = f'server="{prom_escape(server_name)}"'
    month = time.strftime("%Y-%m", time.localtime(server["now"]))
    lines = [
        "# HELP awg_current_online Current number of online peers.",
        "# TYPE awg_current_online gauge",
        f"awg_current_online{{{label}}} {summary['online']}",
        "# HELP awg_dau Daily active peers (last 24 hours).",
        "# TYPE awg_dau gauge",
        f"awg_dau{{{label}}} {summary['active_24h']}",
        "# HELP awg_mau Monthly active peers (last 30 days).",
        "# TYPE awg_mau gauge",
        f"awg_mau{{{label}}} {summary['active_30d']}",
        "# HELP awg_mau_abs Active peers in the current calendar month.",
        "# TYPE awg_mau_abs gauge",
        f'awg_mau_abs{{{label},month="{month}"}} {summary["mau_abs"]}',
        "# HELP awg_configured_peers Number of configured peers.",
        "# TYPE awg_configured_peers gauge",
        f"awg_configured_peers{{{label}}} {summary['total_peers']}",
        "# HELP awg_status Collector status (1 = OK, 0 = error).",
        "# TYPE awg_status gauge",
        f"awg_status{{{label}}} {server['status']}",
        "# HELP awg_peer_upload_bytes_total Bytes uploaded by peer (server rx).",
        "# TYPE awg_peer_upload_bytes_total counter",
        "# HELP awg_peer_download_bytes_total Bytes downloaded by peer (server tx).",
        "# TYPE awg_peer_download_bytes_total counter",
        "# HELP awg_peer_online Whether the peer had a recent handshake (1/0).",
        "# TYPE awg_peer_online gauge",
        "# HELP awg_peer_last_handshake_seconds Unix timestamp of last handshake.",
        "# TYPE awg_peer_last_handshake_seconds gauge",
        "# HELP awg_peer_last_active_seconds Unix timestamp of last activity (handshake or traffic).",
        "# TYPE awg_peer_last_active_seconds gauge",
    ]
    for peer in overview["peers"]:
        plabels = (
            f'peer="{prom_escape(peer["ip"])}",'
            f'name="{prom_escape(peer["name"])}",'
            f'interface="{prom_escape(peer["interface"] or "")}"'
        )
        lines.append(f"awg_peer_upload_bytes_total{{{plabels}}} {peer['upload_total']}")
        lines.append(f"awg_peer_download_bytes_total{{{plabels}}} {peer['download_total']}")
        lines.append(f"awg_peer_online{{{plabels}}} {1 if peer['online'] else 0}")
        lines.append(f"awg_peer_last_handshake_seconds{{{plabels}}} {peer['last_handshake']}")
        lines.append(f"awg_peer_last_active_seconds{{{plabels}}} {peer['last_active']}")
    return "\n".join(lines) + "\n"

