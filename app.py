#!/usr/bin/env python3
"""Amnezia VPN Activity Dashboard.

A dependency-free (Python standard library only) collector + web dashboard for
self-hosted AmneziaWG servers. It reads `awg show all dump` (either via Docker
API or a custom command), stores snapshots in SQLite and serves:

  * /                 - single page activity dashboard
  * /api/overview     - JSON API used by the UI
  * /metrics          - Prometheus metrics (compatible with amneziawg-exporter)
  * /healthz          - health check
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
import signal
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable

import management

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
_REMOTE_MON_CACHE: dict[str, Any] = {"ts": 0.0, "clients_text": ""}
_REMOTE_MON_LOCK = threading.Lock()
LOG = logging.getLogger("amnezia-dashboard")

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

SCHEMA = """
CREATE TABLE IF NOT EXISTS peers (
    public_key      TEXT PRIMARY KEY,
    container       TEXT,
    interface       TEXT,
    allowed_ip      TEXT,
    endpoint        TEXT,
    first_seen      INTEGER NOT NULL,
    last_seen       INTEGER NOT NULL,
    last_handshake  INTEGER NOT NULL DEFAULT 0,
    last_active     INTEGER NOT NULL DEFAULT 0,
    last_rx         INTEGER NOT NULL DEFAULT 0,
    last_tx         INTEGER NOT NULL DEFAULT 0,
    online          INTEGER NOT NULL DEFAULT 0,
    alias           TEXT,
    name_source     TEXT,
    present         INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS samples (
    ts          INTEGER NOT NULL,
    public_key  TEXT NOT NULL,
    container   TEXT,
    interface   TEXT,
    rx          INTEGER NOT NULL DEFAULT 0,
    tx          INTEGER NOT NULL DEFAULT 0,
    handshake   INTEGER NOT NULL DEFAULT 0,
    online      INTEGER NOT NULL DEFAULT 0,
    endpoint    TEXT,
    rx_delta    INTEGER NOT NULL DEFAULT 0,
    tx_delta    INTEGER NOT NULL DEFAULT 0,
    dt          INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ts, public_key)
);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);
CREATE INDEX IF NOT EXISTS idx_samples_peer_ts ON samples(public_key, ts);

CREATE TABLE IF NOT EXISTS snapshots (
    ts           INTEGER PRIMARY KEY,
    online       INTEGER NOT NULL DEFAULT 0,
    online_max   INTEGER NOT NULL DEFAULT 0,
    active_24h   INTEGER NOT NULL DEFAULT 0,
    active_30d   INTEGER NOT NULL DEFAULT 0,
    total_peers  INTEGER NOT NULL DEFAULT 0,
    rx_total     INTEGER NOT NULL DEFAULT 0,
    tx_total     INTEGER NOT NULL DEFAULT 0,
    rx_delta     INTEGER NOT NULL DEFAULT 0,
    tx_delta     INTEGER NOT NULL DEFAULT 0,
    dt           INTEGER NOT NULL DEFAULT 0,
    status       INTEGER NOT NULL DEFAULT 1,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(ts);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          INTEGER NOT NULL,
    public_key  TEXT NOT NULL,
    type        TEXT NOT NULL,
    endpoint    TEXT,
    allowed_ip  TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class Config:
    def __init__(self) -> None:
        self.host = os.environ.get("DASHBOARD_HOST", "0.0.0.0")
        self.port = env_int("DASHBOARD_PORT", 8080)
        self.db_path = os.environ.get("DASHBOARD_DB", "/data/activity.db")
        raw_containers = os.environ.get("AWG_CONTAINERS", "amnezia-awg2")
        self.containers = [c.strip() for c in raw_containers.split(",") if c.strip()] or ["amnezia-awg2"]
        self.dump_command = (os.environ.get("AWG_DUMP_COMMAND") or "").strip() or None
        self.docker_socket = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
        self.scrape_interval = max(5, env_int("SCRAPE_INTERVAL", 20))
        self.tracker_interval = max(15, env_int("TRACKER_INTERVAL", 60))
        self.online_window = max(30, env_int("ONLINE_WINDOW", ONLINE_WINDOW_DEFAULT))
        self.retention_days = max(1, env_int("RETENTION_DAYS", 30))
        self.clients_file = os.environ.get("CLIENTS_FILE", str(APP_DIR / "clients.json"))
        # Optional command that prints Amnezia's clientsTable JSON, e.g.
        # "docker exec amnezia-awg2 cat /opt/amnezia/awg/clientsTable".
        self.clients_command = (os.environ.get("AWG_CLIENTS_COMMAND") or "").strip() or None
        # Optional override for the in-container path of clientsTable.
        self.clients_path = (os.environ.get("AWG_CLIENTS_PATH") or "").strip() or None
        self.server_name = os.environ.get("SERVER_NAME", "").strip() or socket.gethostname()
        self.username = os.environ.get("DASHBOARD_USER", "admin")
        self.password = os.environ.get("DASHBOARD_PASSWORD", "")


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
# Database helpers
# ---------------------------------------------------------------------------


def connect(db_path: str) -> sqlite3.Connection:
    parent = Path(db_path).parent
    if str(parent) not in ("", "."):
        parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def init_db(db_path: str) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        # Migration for databases created before traffic-based activity tracking.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(peers)")}
        if "last_active" not in columns:
            conn.execute("ALTER TABLE peers ADD COLUMN last_active INTEGER NOT NULL DEFAULT 0")
        if "name_source" not in columns:
            conn.execute("ALTER TABLE peers ADD COLUMN name_source TEXT")
        conn.commit()
    finally:
        conn.close()
    management.init_management_db(db_path)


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


def record_failure(conn: sqlite3.Connection, now: int, error: str) -> None:
    last = conn.execute("SELECT * FROM snapshots ORDER BY ts DESC LIMIT 1").fetchone()
    if last is not None:
        online = last["online"]
        online_max = last["online_max"]
        active_24h = last["active_24h"]
        active_30d = last["active_30d"]
        total_peers = last["total_peers"]
        rx_total = last["rx_total"]
        tx_total = last["tx_total"]
        dt = max(1, now - last["ts"])
    else:
        online = online_max = active_24h = active_30d = total_peers = rx_total = tx_total = 0
        dt = 0
    conn.execute(
        """
        INSERT OR REPLACE INTO snapshots
        (ts, online, online_max, active_24h, active_30d, total_peers, rx_total, tx_total,
         rx_delta, tx_delta, dt, status, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, 0, ?)
        """,
        (now, online, online_max, active_24h, active_30d, total_peers, rx_total, tx_total, dt, error[:500]),
    )
    conn.commit()


def scrape_once(
    conn: sqlite3.Connection,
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
    prev_snap = conn.execute("SELECT ts FROM snapshots ORDER BY ts DESC LIMIT 1").fetchone()
    dt = max(1, now - prev_snap["ts"]) if prev_snap is not None else 0
    prev_rows = {row["public_key"]: row for row in conn.execute("SELECT * FROM peers")}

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
            prev_rx = int(prev["last_rx"]) if prev is not None else peer["rx"]
            prev_tx = int(prev["last_tx"]) if prev is not None else peer["tx"]
            rx_delta = peer["rx"] - prev_rx if prev is not None and peer["rx"] >= prev_rx else 0
            tx_delta = peer["tx"] - prev_tx if prev is not None and peer["tx"] >= prev_tx else 0

            handshake = peer["latest_handshake"]
            prev_active = int(prev["last_active"] or 0) if prev is not None else 0
            last_active = max(prev_active, handshake)
            # Fallback for AWG builds that do not populate latest_handshake: count
            # transfer counter growth as peer activity.
            if rx_delta > 0 or tx_delta > 0:
                last_active = max(last_active, now)
            handshake_recent = handshake > 0 and (now - handshake) <= online_window
            traffic_recent = last_active > 0 and (now - last_active) <= online_window
            online_flag = 1 if (handshake_recent or traffic_recent) else 0
            was_online = int(prev["online"]) if prev is not None else 0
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
                conn.execute(
                    "INSERT INTO events (ts, public_key, type, endpoint, allowed_ip) VALUES (?, ?, 'connect', ?, ?)",
                    (now, key, peer["endpoint"], peer["allowed_ip"]),
                )
            elif was_online and not online_flag:
                endpoint = peer["endpoint"] or (prev["endpoint"] if prev is not None else None)
                conn.execute(
                    "INSERT INTO events (ts, public_key, type, endpoint, allowed_ip) VALUES (?, ?, 'disconnect', ?, ?)",
                    (now, key, endpoint, peer["allowed_ip"]),
                )

            conn.execute(
                """
                INSERT INTO peers
                (public_key, container, interface, allowed_ip, endpoint, first_seen, last_seen,
                 last_handshake, last_active, last_rx, last_tx, online, alias, name_source, present)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(public_key) DO UPDATE SET
                    container=excluded.container,
                    interface=excluded.interface,
                    allowed_ip=excluded.allowed_ip,
                    endpoint=excluded.endpoint,
                    last_seen=excluded.last_seen,
                    last_handshake=excluded.last_handshake,
                    last_active=excluded.last_active,
                    last_rx=excluded.last_rx,
                    last_tx=excluded.last_tx,
                    online=excluded.online,
                    alias=excluded.alias,
                    name_source=excluded.name_source,
                    present=1
                """,
                (
                    key,
                    container,
                    peer["interface"],
                    peer["allowed_ip"],
                    peer["endpoint"],
                    now,
                    now,
                    handshake,
                    last_active,
                    peer["rx"],
                    peer["tx"],
                    online_flag,
                    alias,
                    name_source,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO samples
                (ts, public_key, container, interface, rx, tx, handshake, online, endpoint,
                 rx_delta, tx_delta, dt)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    key,
                    container,
                    peer["interface"],
                    peer["rx"],
                    peer["tx"],
                    handshake,
                    online_flag,
                    peer["endpoint"],
                    rx_delta,
                    tx_delta,
                    dt if prev is not None else 0,
                ),
            )

    if parsed_any:
        # Peers that disappeared from a successfully scraped container are no longer present.
        for container, seen in seen_by_container.items():
            rows = conn.execute(
                "SELECT public_key, endpoint, allowed_ip, online FROM peers WHERE container=? AND present=1",
                (container,),
            ).fetchall()
            for row in rows:
                if row["public_key"] in seen:
                    continue
                if int(row["online"]):
                    conn.execute(
                        "INSERT INTO events (ts, public_key, type, endpoint, allowed_ip) VALUES (?, ?, 'disconnect', ?, ?)",
                        (now, row["public_key"], row["endpoint"], row["allowed_ip"]),
                    )
                conn.execute(
                    "UPDATE peers SET present=0, online=0 WHERE public_key=?",
                    (row["public_key"],),
                )
        conn.execute(
            """
            INSERT OR REPLACE INTO snapshots
            (ts, online, online_max, active_24h, active_30d, total_peers, rx_total, tx_total,
             rx_delta, tx_delta, dt, status, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL)
            """,
            (
                now,
                online_count,
                online_count,
                active_24h,
                active_30d,
                sum(len(s) for s in seen_by_container.values()),
                rx_total,
                tx_total,
                rx_delta_total,
                tx_delta_total,
                dt,
            ),
        )
    else:
        conn.execute(
            """
            INSERT OR REPLACE INTO snapshots
            (ts, online, online_max, active_24h, active_30d, total_peers, rx_total, tx_total,
             rx_delta, tx_delta, dt, status, error)
            SELECT ?, online, online_max, active_24h, active_30d, total_peers, rx_total, tx_total,
                   0, 0, ?, 0, ?
            FROM snapshots ORDER BY ts DESC LIMIT 1
            """,
            (now, dt, "; ".join(errors)[:500]),
        )

    if retention_days:
        cutoff = now - retention_days * DAY
        conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        conn.execute("DELETE FROM snapshots WHERE ts < ?", (cutoff,))
        conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
    conn.commit()
    return {
        "status": 1 if parsed_any else 0,
        "online": online_count,
        "active_24h": active_24h,
        "active_30d": active_30d,
        "total_peers": sum(len(s) for s in seen_by_container.values()) if parsed_any else 0,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Docker API exec (stdlib only)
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
        remote = management.collect_remote_monitor(cfg.db_path)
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
        if management.has_servers(cfg.db_path):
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
    if management.has_servers(cfg.db_path):
        with _REMOTE_MON_LOCK:
            cached = _REMOTE_MON_CACHE.get("clients_text") or ""
            fresh = (time.time() - float(_REMOTE_MON_CACHE.get("ts") or 0)) < 60
        if fresh and cached:
            return parse_clients_table(cached)
        try:
            remote = management.collect_remote_monitor(cfg.db_path)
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


def bucket_series(conn: sqlite3.Connection, start: int, now: int, bucket: int) -> tuple[list[int], list[dict[str, Any]]]:
    first_bucket = (start // bucket) * bucket
    last_bucket = (now // bucket) * bucket
    buckets = list(range(first_bucket, last_bucket + bucket, bucket))
    rows = conn.execute(
        """
        SELECT (ts / ?) * ? AS b,
               AVG(online) AS online_avg,
               MAX(online) AS online_max,
               SUM(rx_delta) AS up_bytes,
               SUM(tx_delta) AS down_bytes,
               COUNT(*) AS n
        FROM snapshots
        WHERE status=1 AND ts >= ?
        GROUP BY b
        ORDER BY b
        """,
        (bucket, bucket, start),
    ).fetchall()
    return buckets, [dict(r) for r in rows]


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
    conn = connect(db_path)
    try:
        last = conn.execute("SELECT * FROM snapshots ORDER BY ts DESC LIMIT 1").fetchone()
        first_snap = conn.execute("SELECT MIN(ts) AS ts FROM snapshots").fetchone()

        buckets, snap_rows = bucket_series(conn, start, now, bucket)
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

        peer_rows = conn.execute(
            """
            SELECT * FROM peers
            WHERE present=1
            ORDER BY online DESC, last_handshake DESC, allowed_ip ASC, public_key ASC
            """
        ).fetchall()

        # Per-peer traffic series for sparklines (aligned with `buckets`).
        traffic_rows = conn.execute(
            """
            SELECT public_key, (ts / ?) * ? AS b, SUM(rx_delta + tx_delta) AS bytes
            FROM samples
            WHERE ts >= ?
            GROUP BY public_key, b
            ORDER BY b
            """,
            (bucket, bucket, start),
        ).fetchall()
        peer_traffic: dict[str, dict[int, int]] = {}
        for r in traffic_rows:
            peer_traffic.setdefault(r["public_key"], {})[int(r["b"])] = int(r["bytes"] or 0)

        peers: list[dict[str, Any]] = []
        download_total = upload_total = 0
        for row in peer_rows:
            key = row["public_key"]
            sample = conn.execute(
                "SELECT rx_delta, tx_delta, dt FROM samples WHERE public_key=? ORDER BY ts DESC LIMIT 1",
                (key,),
            ).fetchone()
            if sample is not None and int(sample["dt"]) > 0:
                down_rate = float(sample["tx_delta"]) / int(sample["dt"])
                up_rate = float(sample["rx_delta"]) / int(sample["dt"])
            else:
                down_rate = up_rate = 0.0
            download_total += int(row["last_tx"] or 0)
            upload_total += int(row["last_rx"] or 0)
            ptraffic = peer_traffic.get(key, {})
            sparkline = [ptraffic.get(b, 0) for b in buckets]
            peers.append(
                {
                    "id": key[:12],
                    "name": peer_display_name(row["alias"], row["allowed_ip"], key),
                    "alias": row["alias"],
                    "name_source": row["name_source"]
                    or ("clients.json" if row["alias"] else "fallback"),
                    "ip": row["allowed_ip"] or "—",
                    "container": row["container"],
                    "interface": row["interface"],
                    "endpoint": row["endpoint"],
                    "online": bool(int(row["online"] or 0)),
                    "last_handshake": int(row["last_handshake"] or 0),
                    "last_active": int(row["last_active"] or 0),
                    "last_seen": int(row["last_seen"] or 0),
                    "download_total": int(row["last_tx"] or 0),
                    "upload_total": int(row["last_rx"] or 0),
                    "download_rate": round(down_rate, 1),
                    "upload_rate": round(up_rate, 1),
                    "sparkline": sparkline,
                }
            )

        events_rows = conn.execute(
            "SELECT * FROM events ORDER BY ts DESC, id DESC LIMIT 30"
        ).fetchall()
        events: list[dict[str, Any]] = []
        for ev in events_rows:
            prow = conn.execute(
                "SELECT alias, allowed_ip FROM peers WHERE public_key=?", (ev["public_key"],)
            ).fetchone()
            alias = prow["alias"] if prow is not None else None
            ip = (prow["allowed_ip"] if prow is not None else None) or ev["allowed_ip"]
            events.append(
                {
                    "ts": int(ev["ts"]),
                    "type": ev["type"],
                    "name": peer_display_name(alias, ip, ev["public_key"]),
                    "ip": ip or "—",
                    "endpoint": ev["endpoint"],
                }
            )

        lt = time.localtime(now)
        month_start = int(time.mktime((lt.tm_year, lt.tm_mon, 1, 0, 0, 0, 0, 0, -1)))
        mau_abs = conn.execute(
            "SELECT COUNT(*) AS c FROM peers WHERE present=1 AND last_handshake >= ?",
            (month_start,),
        ).fetchone()["c"]

        online = int(last["online"]) if last is not None else 0
        active_24h = int(last["active_24h"]) if last is not None else 0
        active_30d = int(last["active_30d"]) if last is not None else 0
        total_peers = int(last["total_peers"]) if last is not None else 0
        status = int(last["status"]) if last is not None else 0
        last_scrape = int(last["ts"]) if last is not None else 0
        error = last["error"] if last is not None else None
        if last is not None and int(last["status"]) == 1 and int(last["dt"]) > 0:
            down_rate_now = float(last["tx_delta"]) / int(last["dt"])
            up_rate_now = float(last["rx_delta"]) / int(last["dt"])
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
                "collected_since": int(first_snap["ts"]) if first_snap and first_snap["ts"] else None,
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
    finally:
        conn.close()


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


# ---------------------------------------------------------------------------
# Collector thread
# ---------------------------------------------------------------------------


class Collector(threading.Thread):
    def __init__(self, cfg: Config, clients: list[dict[str, Any]], stop_event: threading.Event) -> None:
        super().__init__(name="awg-collector", daemon=True)
        self.cfg = cfg
        self.clients = clients
        self.stop_event = stop_event

    def run(self) -> None:
        while not self.stop_event.is_set():
            started = time.time()
            now = int(started)
            try:
                results = collect_all(self.cfg)
                server_clients = collect_server_clients(self.cfg)
                conn = connect(self.cfg.db_path)
                try:
                    outcome = scrape_once(
                        conn,
                        now,
                        results,
                        self.clients,
                        self.cfg.online_window,
                        self.cfg.retention_days,
                        server_clients,
                    )
                    if outcome["status"]:
                        LOG.info(
                            "collected: online=%s peers=%s active24h=%s errors=%s",
                            outcome["online"],
                            outcome["total_peers"],
                            outcome["active_24h"],
                            outcome["errors"] or "none",
                        )
                    else:
                        LOG.error("collection failed: %s", "; ".join(outcome["errors"]))
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001
                LOG.exception("collector cycle failed: %s", exc)
                try:
                    conn = connect(self.cfg.db_path)
                    try:
                        record_failure(conn, now, str(exc))
                    finally:
                        conn.close()
                except Exception:  # noqa: BLE001
                    LOG.exception("failed to record failure")
            elapsed = time.time() - started
            self.stop_event.wait(max(1.0, self.cfg.scrape_interval - elapsed))


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------


CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "AmneziaDashboard/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def cfg(self) -> Config:
        return self.server.cfg  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        LOG.debug("%s - %s", self.address_string(), fmt % args)

    def _authorized(self) -> bool:
        cfg = self.cfg
        if not cfg.password:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except Exception:  # noqa: BLE001
            return False
        expected = f"{cfg.username}:{cfg.password}"
        return hmac.compare_digest(decoded, expected)

    def _send(
        self,
        status: int,
        body: bytes | str,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, json.dumps(payload, separators=(",", ":")))

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def _read_body_bytes(self, max_bytes: int = 256 * 1024 * 1024) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            raise ValueError("request body is required")
        if length > max_bytes:
            raise management.ManagementError("Database file is too large (max 256 MB)", 413)
        remaining = length
        chunks: list[bytes] = []
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1024 * 1024))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        if remaining:
            raise ValueError("incomplete request body")
        return b"".join(chunks)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1024 * 1024:
            raise ValueError("request body too large")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _handle_management(self, method: str, path: str) -> bool:
        """Handle /api/servers and /api/cloudflare management routes. Returns True if handled."""
        cfg = self.cfg
        if path == "/api/cloudflare":
            if method == "GET":
                self._json(200, {"cloudflare": management.get_cloudflare(cfg.db_path)})
                return True
            if method in ("POST", "PATCH"):
                data = self._read_json()
                self._json(200, {"cloudflare": management.update_cloudflare(cfg.db_path, data)})
                return True
            return False
        if path == "/api/cloudflare/deploy" and method == "POST":
            self._json(200, management.cloudflare_deploy(cfg.db_path))
            return True
        if path == "/api/cloudflare/test" and method == "POST":
            self._json(200, management.cloudflare_test(cfg.db_path))
            return True
        if path == "/api/db" and method == "GET":
            self._json(200, {"database": management.tower_info(cfg.db_path)})
            return True
        if path == "/api/db/export" and method == "GET":
            management.check_locked(cfg.db_path, "database", "tower")
            data, filename, version = management.export_tower_db(cfg.db_path)
            self._send(200, data, "application/octet-stream", {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Tower-Schema-Version": str(version),
            })
            return True
        if path == "/api/db/import" and method == "POST":
            management.check_locked(cfg.db_path, "database", "tower")
            active = [j for j in management.list_jobs(cfg.db_path, 200)
                      if j.get("status") in ("queued", "running")]
            if active:
                raise management.ManagementError(
                    f"Wait for active job #{active[0]['id']} to finish before importing the database", 409)
            raw = self._read_body_bytes()
            candidate = management.save_import_candidate(raw)
            def _import_runner(ctx, candidate=candidate):
                ctx.update(20, "Applying validated tower database…")
                try:
                    result = management.import_tower_db(candidate, cfg.db_path)
                    management.recover_jobs(cfg.db_path)
                    ctx.update(92, "Database imported; reloading panel state…")
                    return result
                finally:
                    management.cleanup_import_candidate(candidate)
            try:
                job = management.start_job(
                    cfg.db_path, target_type="database", target_key="tower",
                    action="import-db", kind="database", runner=_import_runner)
            except Exception:
                management.cleanup_import_candidate(candidate)
                raise
            self._json(202, {"job": job})
            return True
        if path == "/api/jobs" and method == "GET":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            limit = int((query.get("limit") or ["30"])[0])
            self._json(200, {"jobs": management.list_jobs(cfg.db_path, max(1, min(limit, 200)))})
            return True
        m = re.match(r"^/api/jobs/(\d+)$", path)
        if m and method == "GET":
            self._json(200, {"job": management.get_job(cfg.db_path, int(m.group(1)), include_result=True)})
            return True
        if path == "/api/users":
            if method == "GET":
                self._json(200, {"users": management.list_panel_users(cfg.db_path)})
                return True
            if method == "POST":
                data = self._read_json()
                result = management.create_panel_user(cfg.db_path, data)
                self._json(202, result)
                return True
            return False
        m = re.match(r"^/api/users/(\d+)$", path)
        if m:
            uid = int(m.group(1))
            if method == "GET":
                self._json(200, {"user": management.get_panel_user(cfg.db_path, uid)})
                return True
            if method in ("PATCH", "POST"):
                data = self._read_json()
                result = management.update_panel_user(cfg.db_path, uid, data)
                self._json(202, result)
                return True
            if method == "DELETE":
                result = management.delete_panel_user(cfg.db_path, uid)
                self._json(202, result)
                return True
            return False
        m = re.match(r"^/api/users/(\d+)/config$", path)
        if m and method == "POST":
            data = self._read_json()
            if data.get("server_id") in (None, "") or not data.get("service"):
                raise management.ManagementError("server_id and service are required", 400)
            job = management.get_panel_user_config_job(
                cfg.db_path, int(m.group(1)), int(data["server_id"]), str(data["service"]))
            self._json(202, {"job": job})
            return True
        m = re.match(r"^/api/servers$", path)
        if m:
            if method == "GET":
                self._json(200, {"servers": management.list_servers(cfg.db_path)})
                return True
            if method == "POST":
                data = self._read_json()
                result = management.create_server(cfg.db_path, data)
                self._json(201, result)
                return True
            return False
        m = re.match(r"^/api/servers/(\d+)$", path)
        if m:
            sid = int(m.group(1))
            if method == "GET":
                self._json(200, {"detail": management.server_detail(cfg.db_path, sid)})
                return True
            if method == "PATCH":
                management.check_locked(cfg.db_path, "server", str(sid))
                data = self._read_json()
                def _upd_runner(ctx, sid=sid, data=data):
                    ctx.update(15, "Testing SSH connection and saving server…")
                    server = management.update_server(cfg.db_path, sid, data)
                    ctx.update(90, "Server updated")
                    return {"server": server}
                job = management.start_job(
                    cfg.db_path, target_type="server", target_key=str(sid),
                    action="update-server", kind="server", runner=_upd_runner)
                self._json(202, {"job": job})
                return True
            if method == "DELETE":
                management.check_locked(cfg.db_path, "server", str(sid))
                def _del_runner(ctx, sid=sid):
                    ctx.update(20, "Deleting server from panel…")
                    management.delete_server(cfg.db_path, sid)
                    ctx.update(90, "Server deleted")
                    return {"ok": True}
                job = management.start_job(
                    cfg.db_path, target_type="server", target_key=str(sid),
                    action="delete-server", kind="server", runner=_del_runner)
                self._json(202, {"job": job})
                return True
            return False
        m = re.match(r"^/api/servers/(\d+)/history$", path)
        if m and method == "GET":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            range_key = str((query.get("range") or ["24h"])[0] or "24h")
            self._json(200, management.get_server_history(cfg.db_path, int(m.group(1)), range_key))
            return True
        m = re.match(r"^/api/servers/(\d+)/services$", path)
        if m:
            if method == "GET":
                self._json(200, management.get_server_services(cfg.db_path, int(m.group(1))))
                return True
            return False
        m = re.match(r"^/api/servers/(\d+)/services/([a-z_]+)$", path)
        if m:
            sid = int(m.group(1))
            service = m.group(2)
            if method == "GET":
                self._json(200, {"service": service,
                                 "config": management.get_server_service_config(cfg.db_path, sid, service),
                                 "services": management.get_server_services(cfg.db_path, sid)})
                return True
            if method in ("PATCH", "POST"):
                management.check_locked(cfg.db_path, "server", str(sid))
                management.check_locked(cfg.db_path, "service", f"{sid}:{service}")
                data = self._read_json()
                result = management.update_server_service(cfg.db_path, sid, service, data)
                self._json(200, {"service": service, "config": result,
                                 "services": management.get_server_services(cfg.db_path, sid)})
                return True
            return False
        m = re.match(r"^/api/servers/(\d+)/services/([a-z_]+)/([a-z]+)$", path)
        if m and method == "POST":
            sid = int(m.group(1)); service = m.group(2); action = m.group(3)
            management.check_locked(cfg.db_path, "server", str(sid))
            management.check_locked(cfg.db_path, "service", f"{sid}:{service}")
            def _runner(ctx, sid=sid, service=service, action=action):
                ctx.update(10, f"Running {action} on {service}…")
                res = management.service_action(cfg.db_path, sid, service, action)
                ctx.update(95, "Finishing…")
                return res
            job = management.start_job(
                cfg.db_path, target_type="service", target_key=f"{sid}:{service}",
                action=action, kind="service", runner=_runner)
            self._json(202, {"job": job})
            return True
        m = re.match(r"^/api/servers/(\d+)/provision$", path)
        if m and method == "POST":
            data = self._read_json()
            services = data.get("services")
            if services is not None and not isinstance(services, list):
                raise ValueError("services must be a list")
            sid = int(m.group(1))
            management.check_locked(cfg.db_path, "server", str(sid))
            deploy = bool(data.get("deploy_cloudflare"))
            svc_list = [str(x) for x in services] if services else None
            def _prov_runner(ctx, sid=sid, svc_list=svc_list, deploy=deploy):
                return management.provision_server(
                    cfg.db_path, sid, svc_list, deploy_cloudflare=deploy, progress=ctx.update)
            job = management.start_job(
                cfg.db_path, target_type="server", target_key=str(sid),
                action="provision", kind="server", runner=_prov_runner)
            self._json(202, {"job": job})
            return True
        m = re.match(r"^/api/servers/(\d+)/(probe|install|users|users/config|users/reset|users/rename|users/delete)$", path)
        if not m:
            return False
        sid = int(m.group(1))
        action = m.group(2)
        if action == "probe" and method == "POST":
            management.check_locked(cfg.db_path, "server", str(sid))
            def _probe_runner(ctx, sid=sid):
                ctx.update(15, "Probing server over SSH…")
                detail = management.server_detail(cfg.db_path, sid)
                ctx.update(90, "Server probed")
                return {"detail": detail}
            job = management.start_job(
                cfg.db_path, target_type="server", target_key=str(sid),
                action="probe-server", kind="server", runner=_probe_runner)
            self._json(202, {"job": job})
            return True
        if action == "install" and method == "POST":
            management.check_locked(cfg.db_path, "server", str(sid))
            data = self._read_json()
            def _inst_runner(ctx, sid=sid, data=data):
                ctx.update(10, "Installing AmneziaWG on server…")
                detail = management.install_server(
                    cfg.db_path, sid,
                    port=int(data["port"]) if data.get("port") else None,
                    subnet=str(data.get("subnet") or "10.8.1.0/24"),
                )
                ctx.update(90, "Refreshing server detail…")
                return {"detail": management.server_detail(cfg.db_path, sid), "install": detail}
            job = management.start_job(
                cfg.db_path, target_type="server", target_key=str(sid),
                action="install-awg", kind="server", runner=_inst_runner)
            self._json(202, {"job": job})
            return True
        if action.startswith("users/"):
            management.check_locked(cfg.db_path, "server", str(sid))
        if action == "users":
            if method == "GET":
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                protocol = str((query.get("protocol") or ["awg"])[0] or "awg").lower()
                if protocol not in ("awg", "xray"):
                    raise management.ManagementError("protocol must be awg or xray")
                self._json(200, {"protocol": protocol, "users": management.list_users(cfg.db_path, sid, protocol)})
                return True
            if method == "POST":
                data = self._read_json()
                protocol = str(data.get("protocol") or "awg").lower()
                if protocol not in ("awg", "xray"):
                    raise management.ManagementError("protocol must be awg or xray")
                management.check_locked(cfg.db_path, "service", f"{sid}:{protocol}")
                def _create_runner(ctx, sid=sid, protocol=protocol, data=data):
                    ctx.update(15, f"Creating {protocol.upper()} user on server…")
                    res = management.create_user(cfg.db_path, sid, str(data.get("name") or ""), protocol)
                    ctx.update(90, "User created and config generated")
                    return res
                job = management.start_job(
                    cfg.db_path, target_type="service", target_key=f"{sid}:{protocol}",
                    action="create-user", kind="user", runner=_create_runner)
                self._json(202, {"job": job})
                return True
            return False
        data = self._read_json() if method == "POST" else {}
        client_id = str(data.get("client_id") or "")
        if not client_id:
            raise management.ManagementError("client_id is required")
        protocol = str(data.get("protocol") or "awg").lower()
        if protocol not in ("awg", "xray"):
            raise management.ManagementError("protocol must be awg or xray")
        if action == "users/config" and method == "POST":
            management.check_locked(cfg.db_path, "service", f"{sid}:{protocol}")
            def _cfg_runner(ctx, sid=sid, client_id=client_id, protocol=protocol):
                ctx.update(25, "Generating config and QR codes…")
                res = management.get_user_config(cfg.db_path, sid, client_id, protocol)
                ctx.update(90, "Config ready")
                return res
            job = management.start_job(
                cfg.db_path, target_type="config", target_key=f"{sid}:{protocol}:{client_id}",
                action="user-config", kind="config", runner=_cfg_runner)
            self._json(202, {"job": job})
            return True
        if action == "users/reset" and method == "POST":
            def _reset_runner(ctx, sid=sid, client_id=client_id, protocol=protocol):
                ctx.update(15, f"Resetting {protocol.upper()} user keys/UUID…")
                res = management.reset_user_config(cfg.db_path, sid, client_id, protocol)
                ctx.update(90, "Keys reset and config generated")
                return res
            job = management.start_job(
                cfg.db_path, target_type="service", target_key=f"{sid}:{protocol}",
                action="reset-user", kind="user", runner=_reset_runner)
            self._json(202, {"job": job})
            return True
        if action == "users/rename" and method == "POST":
            def _rename_runner(ctx, sid=sid, client_id=client_id, protocol=protocol, name=str(data.get("name") or "")):
                ctx.update(20, "Renaming user…")
                res = management.rename_user(cfg.db_path, sid, client_id, name, protocol)
                ctx.update(90, "User renamed")
                return res
            job = management.start_job(
                cfg.db_path, target_type="service", target_key=f"{sid}:{protocol}",
                action="rename-user", kind="user", runner=_rename_runner)
            self._json(202, {"job": job})
            return True
        if action == "users/delete" and method == "POST":
            def _delete_runner(ctx, sid=sid, client_id=client_id, protocol=protocol):
                ctx.update(20, "Deleting user from server…")
                management.delete_user(cfg.db_path, sid, client_id, protocol)
                ctx.update(90, "User deleted")
                return {"ok": True}
            job = management.start_job(
                cfg.db_path, target_type="service", target_key=f"{sid}:{protocol}",
                action="delete-user", kind="user", runner=_delete_runner)
            self._json(202, {"job": job})
            return True
        return False

    def _management_wrapper(self, method: str) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            handled = self._handle_management(method, parsed.path)
        except management.ManagementError as exc:
            self._json(exc.status, {"error": exc.message})
            return
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            LOG.exception("management request failed")
            self._json(500, {"error": str(exc)})
            return
        if not handled:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._json(401, {"error": "authentication required"})
            return
        self._management_wrapper("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        if not self._authorized():
            self._json(401, {"error": "authentication required"})
            return
        self._management_wrapper("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._authorized():
            self._json(401, {"error": "authentication required"})
            return
        self._management_wrapper("DELETE")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        cfg = self.cfg

        if path == "/healthz":
            self._send(200, json.dumps({"ok": True}), "application/json; charset=utf-8")
            return

        if not self._authorized():
            self._send(
                401,
                json.dumps({"error": "authentication required"}),
                extra_headers={"WWW-Authenticate": 'Basic realm="Amnezia Dashboard"'},
            )
            return

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return

        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            self._serve_static(rel)
            return

        if (path.startswith("/api/servers") or path.startswith("/api/cloudflare")
                or path.startswith("/api/jobs") or path.startswith("/api/users")
                or path.startswith("/api/db")):
            try:
                handled = self._handle_management("GET", path)
            except management.ManagementError as exc:
                self._json(exc.status, {"error": exc.message})
                return
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            except Exception as exc:  # noqa: BLE001
                LOG.exception("management GET failed")
                self._json(500, {"error": str(exc)})
                return
            if handled:
                return

        if path == "/api/overview":
            range_key = (query.get("range") or ["24h"])[0]
            try:
                data = build_overview(
                    cfg.db_path,
                    range_key,
                    cfg.online_window,
                    cfg.server_name,
                    cfg.containers,
                )
                self._json(200, data)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("overview failed")
                self._json(500, {"error": str(exc)})
            return

        if path == "/metrics":
            try:
                text = build_metrics(cfg.db_path, cfg.online_window, cfg.server_name)
                self._send(200, text, "text/plain; version=0.0.4; charset=utf-8")
            except Exception as exc:  # noqa: BLE001
                LOG.exception("metrics failed")
                self._send(500, f"# error: {exc}\n", "text/plain; charset=utf-8")
            return

        self._json(404, {"error": "not found"})

    def _serve_static(self, rel: str) -> None:
        rel = rel.lstrip("/")
        candidate = (STATIC_DIR / rel).resolve()
        try:
            candidate.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self._json(403, {"error": "forbidden"})
            return
        if not candidate.is_file():
            self._json(404, {"error": "not found"})
            return
        try:
            data = candidate.read_bytes()
        except OSError:
            self._json(404, {"error": "not found"})
            return
        ctype = CONTENT_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
        self._send(200, data, ctype)


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], cfg: Config) -> None:
        self.cfg = cfg
        super().__init__(addr, DashboardHandler)


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = Config()
    init_db(cfg.db_path)
    management.recover_jobs(cfg.db_path)
    management.start_quota_worker(cfg.db_path)
    management.start_tracker_worker(cfg.db_path, cfg.tracker_interval, cfg.retention_days)
    clients = load_clients(cfg.clients_file)

    stop_event = threading.Event()
    collector = Collector(cfg, clients, stop_event)
    collector.start()

    httpd = DashboardServer((cfg.host, cfg.port), cfg)

    def shutdown(signum: int, _frame: Any) -> None:
        LOG.info("signal %s received, shutting down", signum)
        stop_event.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    LOG.info(
        "Amnezia dashboard listening on http://%s:%s (db=%s, containers=%s, interval=%ss)",
        cfg.host,
        cfg.port,
        cfg.db_path,
        ",".join(cfg.containers),
        cfg.scrape_interval,
    )
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        stop_event.set()
        httpd.server_close()


if __name__ == "__main__":
    main()
