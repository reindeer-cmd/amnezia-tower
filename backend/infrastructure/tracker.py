"""Tower-side per-server collection: server info, service state and history.

The tower panel polls every configured server over SSH; no remote collector
service is required. Samples are stored in `server_history`.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy import delete, func
from sqlmodel import select

from . import core as _core
from . import orm
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v

TRACKER_SERVICES = [
    ("awg", "AmneziaWG", "awg"),
    ("xray", "Xray core", "xray"),
    ("cloudflare", "Cloudflare agent", "amnezia-xray-cf"),
    ("dns", "Amnezia DNS", "amnezia-dns"),
    ("telegram_mt", "Telegram MTProxy", "amnezia-mtproxy"),
    ("telegram_web", "Telegram Web proxy", "amnezia-tproxy"),
]

HISTORY_RANGES = {
    "1h": 3600,
    "6h": 6 * 3600,
    "24h": 86400,
    "7d": 7 * 86400,
    "30d": 30 * 86400,
}
HISTORY_BUCKET_SECONDS = {
    "1h": 15,
    "6h": 60,
    "24h": 300,
    "7d": 1800,
    "30d": 7200,
}
MAX_HISTORY_POINTS = 400

_TRACKER_THREAD: threading.Thread | None = None
_TRACKER_STOP = threading.Event()


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


def _float(value: Any, default: float | None = 0.0) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _service_containers(server: dict[str, Any]) -> dict[str, str]:
    return {
        "awg": str(server.get("container") or "amnezia-awg2"),
        "xray": str(server.get("xray_container") or "amnezia-xray"),
        "cloudflare": "amnezia-xray-cf",
        "dns": "amnezia-dns",
        "telegram_mt": "amnezia-mtproxy",
        "telegram_web": "amnezia-tproxy",
    }


def _tracker_script(server: dict[str, Any]) -> str:
    containers = _service_containers(server)
    awg_c = _sh_quote(containers["awg"])
    xray_c = _sh_quote(containers["xray"])
    return (
        "set -u\n"
        'if [ "$(id -u)" = "0" ]; then SUDO=""; '
        'elif sudo -n true 2>/dev/null; then SUDO="sudo -n "; '
        'else echo "AMNZ: need root or passwordless sudo" >&2; exit 99; fi\n'
        "printf '\\n::HOSTNAME::\\n'; hostname 2>/dev/null || true\n"
        "printf '\\n::OS::\\n'; (. /etc/os-release 2>/dev/null && echo \"${PRETTY_NAME:-unknown}\") || uname -sr\n"
        "printf '\\n::UPTIME::\\n'; awk '{print $1}' /proc/uptime 2>/dev/null || true\n"
        "printf '\\n::LOAD::\\n'; cat /proc/loadavg 2>/dev/null || true\n"
        "printf '\\n::NPROC::\\n'; nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo 2>/dev/null || true\n"
        "printf '\\n::MEMINFO::\\n'; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo 2>/dev/null || true\n"
        "printf '\\n::DISK::\\n'; df -Pk / 2>/dev/null | tail -1 || true\n"
        "printf '\\n::NET::\\n'; cat /proc/net/dev 2>/dev/null || true\n"
        "printf '\\n::DOCKER::\\n'; "
        "if command -v docker >/dev/null 2>&1; then $SUDO docker ps -a --format '{{.Names}}\\t{{.Status}}' 2>&1 || true; else echo MISSING; fi\n"
        f"printf '\\n::AWGDUMP::\\n'; $SUDO docker exec {awg_c} awg show all dump 2>/dev/null || true\n"
        f"printf '\\n::XRAY::\\n'; $SUDO docker exec {xray_c} cat /opt/amnezia/xray/server.json 2>/dev/null || true\n"
        "printf '\\n::ENFORCER::\\n'; cat /opt/amnezia-tower/enforcer-state.json 2>/dev/null || true\n"
        "printf '\\n::END::\\n'\n"
    )


def _parse_awg_summary(text: str, now: int) -> dict[str, int]:
    peers = 0
    online = 0
    rx = tx = 0
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            parts = line.split()
        if len(parts) < 9 or len(parts) > 9:
            continue
        handshake = _int(parts[5])
        prx = _int(parts[6])
        ptx = _int(parts[7])
        peers += 1
        rx += prx
        tx += ptx
        if handshake > 0 and now - handshake <= 300:
            online += 1
    return {"awg_peers": peers, "awg_online": online, "awg_rx": rx, "awg_tx": tx}


def _parse_xray_client_count(text: str) -> int:
    try:
        cfg = json.loads(text) if (text or "").strip() else {}
    except Exception:
        return 0
    inbounds = cfg.get("inbounds") if isinstance(cfg, dict) else None
    if not isinstance(inbounds, list):
        return 0
    total = 0
    for ib in inbounds:
        if not isinstance(ib, dict):
            continue
        settings = ib.get("settings")
        if not isinstance(settings, dict):
            continue
        clients = settings.get("clients")
        if isinstance(clients, list):
            total += len(clients)
    return total


def _parse_collection_output(out: str, server: dict[str, Any], now: int) -> dict[str, Any]:
    sections = _parse_marked_sections(out)
    load_parts = sections.get("LOAD", "").split()
    load1 = _float(load_parts[0], None) if len(load_parts) > 0 else None
    load5 = _float(load_parts[1], None) if len(load_parts) > 1 else None
    load15 = _float(load_parts[2], None) if len(load_parts) > 2 else None

    mem_total = mem_avail = 0
    for line in sections.get("MEMINFO", "").splitlines():
        if line.startswith("MemTotal:"):
            mem_total = _int(line.split()[1]) * 1024
        elif line.startswith("MemAvailable:"):
            mem_avail = _int(line.split()[1]) * 1024

    disk_total = disk_used = 0
    disk_parts = sections.get("DISK", "").split()
    if len(disk_parts) >= 3:
        disk_total = _int(disk_parts[1]) * 1024
        disk_used = _int(disk_parts[2]) * 1024

    net_rx = net_tx = 0
    for line in sections.get("NET", "").splitlines():
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        if iface.strip() == "lo":
            continue
        cols = rest.split()
        if len(cols) >= 9:
            net_rx += _int(cols[0])
            net_tx += _int(cols[8])

    docker_raw = sections.get("DOCKER", "").strip()
    docker_ok = bool(docker_raw) and docker_raw != "MISSING" and "command not found" not in docker_raw.lower()
    containers: dict[str, dict[str, Any]] = {}
    if docker_ok:
        for line in docker_raw.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            name, status = parts[0].strip(), parts[1].strip()
            containers[name] = {
                "status": status,
                "running": status.lower().startswith("up"),
                "health": ("healthy" if "(healthy)" in status.lower()
                           else ("unhealthy" if "unhealthy" in status.lower()
                                 else ("running" if status.lower().startswith("up") else "stopped"))),
            }
    services: dict[str, Any] = {}
    labels = {svc_id: label for svc_id, label, _container in TRACKER_SERVICES}
    for svc_id, container in _service_containers(server).items():
        label = labels.get(svc_id, svc_id)
        state = containers.get(container)
        services[svc_id] = {
            "label": label,
            "container": container,
            "exists": state is not None,
            "running": bool(state and state.get("running")),
            "status": state.get("status") if state else "missing",
            "health": state.get("health") if state else "missing",
        }
    docker_total = len(containers)
    docker_running = sum(1 for c in containers.values() if c.get("running"))

    awg = _parse_awg_summary(sections.get("AWGDUMP", ""), now)
    xray_clients = _parse_xray_client_count(sections.get("XRAY", ""))
    enforcer: dict[str, Any] = {}
    enforcer_raw = sections.get("ENFORCER", "").strip()
    if enforcer_raw:
        try:
            parsed = json.loads(enforcer_raw)
            if isinstance(parsed, dict):
                enforcer = parsed
        except Exception:
            enforcer = {}

    uptime = _float(sections.get("UPTIME", ""), None)
    return {
        "hostname": (sections.get("HOSTNAME", "").splitlines() or [""])[0].strip(),
        "os_name": (sections.get("OS", "").splitlines() or [""])[0].strip(),
        "uptime_s": int(uptime) if uptime is not None else None,
        "load1": load1,
        "load5": load5,
        "load15": load15,
        "cpu_count": _int(sections.get("NPROC", "")),
        "mem_total": mem_total or None,
        "mem_used": (mem_total - max(0, mem_avail)) if mem_total else None,
        "disk_total": disk_total or None,
        "disk_used": disk_used or None,
        "net_rx": net_rx,
        "net_tx": net_tx,
        "docker_running": docker_running,
        "docker_total": docker_total,
        **awg,
        "xray_clients": xray_clients,
        "services_json": json.dumps(services, separators=(",", ":")),
        "enforcer_json": json.dumps(enforcer, separators=(",", ":")),
        "error": None,
    }


def _collect_one(server: dict[str, Any], now: int) -> dict[str, Any]:
    start = time.monotonic()
    try:
        out = _run_ssh(server, _tracker_script(server), timeout=18)
        metrics = _parse_collection_output(out, server, now)
        metrics["reachable"] = 1
        metrics["latency_ms"] = round((time.monotonic() - start) * 1000, 1)
        metrics["error"] = None
        return metrics
    except Exception as exc:  # noqa: BLE001
        err = getattr(exc, "message", str(exc)) or "SSH collection failed"
        return {
            "reachable": 0,
            "latency_ms": round((time.monotonic() - start) * 1000, 1),
            "hostname": "", "os_name": "", "uptime_s": None,
            "load1": None, "load5": None, "load15": None, "cpu_count": 0,
            "mem_total": None, "mem_used": None, "disk_total": None, "disk_used": None,
            "net_rx": 0, "net_tx": 0, "docker_running": 0, "docker_total": 0,
            "awg_peers": 0, "awg_online": 0, "awg_rx": 0, "awg_tx": 0,
            "xray_clients": 0, "services_json": "{}", "enforcer_json": "{}",
            "error": err[:500],
        }


def record_sample(db_path: str, server_id: int, metrics: dict[str, Any], ts: int | None = None,
                  retention_days: int | None = None) -> int:
    now = int(ts or time.time())
    with orm.session_scope(db_path) as session:
        row = orm.ServerHistory(
            server_id=int(server_id), ts=now,
            reachable=int(metrics.get("reachable") or 0),
            latency_ms=metrics.get("latency_ms"),
            hostname=metrics.get("hostname") or "",
            os_name=metrics.get("os_name") or "",
            uptime_s=metrics.get("uptime_s"),
            load1=metrics.get("load1"), load5=metrics.get("load5"), load15=metrics.get("load15"),
            cpu_count=metrics.get("cpu_count") or 0,
            mem_total=metrics.get("mem_total"), mem_used=metrics.get("mem_used"),
            disk_total=metrics.get("disk_total"), disk_used=metrics.get("disk_used"),
            net_rx=metrics.get("net_rx") or 0, net_tx=metrics.get("net_tx") or 0,
            docker_running=metrics.get("docker_running") or 0,
            docker_total=metrics.get("docker_total") or 0,
            awg_peers=metrics.get("awg_peers") or 0,
            awg_online=metrics.get("awg_online") or 0,
            awg_rx=metrics.get("awg_rx") or 0,
            awg_tx=metrics.get("awg_tx") or 0,
            xray_clients=metrics.get("xray_clients") or 0,
            services_json=metrics.get("services_json") or "{}",
            enforcer_json=metrics.get("enforcer_json") or "{}",
            error=metrics.get("error"),
        )
        session.add(row)
        server = session.get(orm.Server, int(server_id))
        if server is not None:
            if int(metrics.get("reachable") or 0):
                server.tracker_reachable = 1
                server.last_seen = now
                server.tracker_error = None
            else:
                server.tracker_reachable = 0
                server.tracker_error = str(metrics.get("error") or "unreachable")[:500]
            session.add(server)
        if retention_days:
            cutoff = now - int(retention_days) * 86400
            session.execute(delete(orm.ServerHistory).where(orm.ServerHistory.ts < cutoff))
        session.commit()
        session.refresh(row)
        return int(row.id)


def collect_once(db_path: str, retention_days: int | None = None, max_workers: int = 4) -> list[dict[str, Any]]:
    with orm.session_scope(db_path) as session:
        servers = [orm.row_dict(r) for r in session.exec(select(orm.Server).order_by(orm.Server.id)).all()]
    if not servers:
        return []
    now = int(time.time())
    results: list[dict[str, Any]] = []
    workers = max(1, min(max_workers, len(servers)))
    if workers == 1:
        for srv in servers:
            metrics = _collect_one(srv, now)
            record_sample(db_path, int(srv["id"]), metrics, now, retention_days)
            results.append({"server_id": int(srv["id"]), "name": srv.get("name"), "reachable": metrics["reachable"]})
        return results
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tower-track") as pool:
        futures = {pool.submit(_collect_one, srv, now): srv for srv in servers}
        for fut in as_completed(futures):
            srv = futures[fut]
            try:
                metrics = fut.result()
            except Exception as exc:  # noqa: BLE001
                metrics = _collect_one_failure(str(exc))
            record_sample(db_path, int(srv["id"]), metrics, now, retention_days)
            results.append({"server_id": int(srv["id"]), "name": srv.get("name"), "reachable": metrics["reachable"]})
    return results


def _collect_one_failure(error: str) -> dict[str, Any]:
    return {
        "reachable": 0, "latency_ms": None, "hostname": "", "os_name": "", "uptime_s": None,
        "load1": None, "load5": None, "load15": None, "cpu_count": 0,
        "mem_total": None, "mem_used": None, "disk_total": None, "disk_used": None,
        "net_rx": 0, "net_tx": 0, "docker_running": 0, "docker_total": 0,
        "awg_peers": 0, "awg_online": 0, "awg_rx": 0, "awg_tx": 0, "xray_clients": 0,
        "services_json": "{}", "enforcer_json": "{}", "error": error[:500],
    }


def _public_point(row: Any) -> dict[str, Any]:
    d = dict(row)
    for key in ("services_json", "enforcer_json"):
        raw = d.pop(key, "{}")
        try:
            d[key[:-5]] = json.loads(raw or "{}")
        except Exception:
            d[key[:-5]] = {}
    return d


def _series_point(row: Any) -> dict[str, Any]:
    return {
        "ts": int(row["ts"]),
        "reachable": int(row["reachable"] or 0),
        "latency_ms": row["latency_ms"],
        "uptime_s": row["uptime_s"],
        "load1": row["load1"],
        "mem_used": row["mem_used"],
        "mem_total": row["mem_total"],
        "disk_used": row["disk_used"],
        "disk_total": row["disk_total"],
        "net_rx": row["net_rx"],
        "net_tx": row["net_tx"],
        "awg_peers": row["awg_peers"],
        "awg_online": row["awg_online"],
        "awg_rx": row["awg_rx"],
        "awg_tx": row["awg_tx"],
        "xray_clients": row["xray_clients"],
        "docker_running": row["docker_running"],
        "docker_total": row["docker_total"],
    }


def get_server_history(db_path: str, server_id: int, range_key: str = "24h") -> dict[str, Any]:
    range_key = (range_key or "24h").lower()
    if range_key not in HISTORY_RANGES:
        raise ManagementError("Unknown history range (use 1h, 6h, 24h, 7d, 30d)", 400)
    now = int(time.time())
    window = HISTORY_RANGES[range_key]
    cutoff = now - window
    with orm.session_scope(db_path) as session:
        server = session.get(orm.Server, int(server_id))
        if server is None:
            raise ManagementError("Server not found", 404)
        server_name = server.name
        history_rows = session.exec(
            select(orm.ServerHistory)
            .where(orm.ServerHistory.server_id == int(server_id), orm.ServerHistory.ts >= cutoff)
            .order_by(orm.ServerHistory.ts.asc())
        ).all()
        latest_row = session.exec(
            select(orm.ServerHistory)
            .where(orm.ServerHistory.server_id == int(server_id))
            .order_by(orm.ServerHistory.ts.desc())
            .limit(1)
        ).first()
        count = session.exec(
            select(func.count()).select_from(orm.ServerHistory).where(
                orm.ServerHistory.server_id == int(server_id), orm.ServerHistory.ts >= cutoff
            )
        ).one()
        rows = [orm.row_dict(r) for r in history_rows]
        latest = orm.row_dict(latest_row) if latest_row is not None else None

    bucket = HISTORY_BUCKET_SECONDS.get(range_key, 60)
    min_interval = max(1, int(math.ceil(window / MAX_HISTORY_POINTS)))
    step_seconds = max(bucket, min_interval)
    series: list[dict[str, Any]] = []
    last_bucket = None
    for row in rows:
        b = int(row["ts"]) // step_seconds
        if b == last_bucket:
            series[-1] = _series_point(row)
        else:
            series.append(_series_point(row))
            last_bucket = b
    latest_public = _public_point(latest) if latest is not None else None
    return {
        "server_id": int(server_id),
        "server_name": server_name,
        "range": range_key,
        "now": now,
        "sample_count": int(count) if count is not None else 0,
        "step_seconds": step_seconds,
        "latest": latest_public,
        "series": series,
    }


def start_tracker_worker(db_path: str, interval: int = 60, retention_days: int = 30) -> threading.Thread:
    global _TRACKER_THREAD
    if _TRACKER_THREAD is not None and _TRACKER_THREAD.is_alive():
        return _TRACKER_THREAD

    def loop() -> None:
        while not _TRACKER_STOP.is_set():
            started = time.time()
            try:
                collect_once(db_path, retention_days=retention_days)
            except Exception:
                pass
            elapsed = time.time() - started
            _TRACKER_STOP.wait(max(5.0, interval - elapsed))

    _TRACKER_THREAD = threading.Thread(target=loop, daemon=True, name="tower-tracker")
    _TRACKER_THREAD.start()
    return _TRACKER_THREAD
