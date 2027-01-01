"""Unified panel users: one panel user may be assigned to multiple servers and
services/protocols. Service-level configs remain on the server; per-user only
holds service selection, credential links and quota/policy fields.
"""
from __future__ import annotations

import datetime as _dt
import json
import secrets
import threading
import time
from typing import Any

from . import core as _core
from . import jobs as _jobs
from . import services as _services
from . import enforcement as _enforcement
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v

PANEL_SERVICES = ["awg", "xray", "telegram_mt", "telegram_web"]
SERVICE_LABELS = {
    "awg": "AmneziaWG", "xray": "Xray VLESS",
    "telegram_mt": "Telegram MTProxy", "telegram_web": "Telegram Web proxy",
}
_QUOTA_THREAD: threading.Thread | None = None
_QUOTA_STOP = threading.Event()


def _servers_map(db_path: str) -> dict[int, str]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT id, name FROM servers").fetchall()
        return {int(r["id"]): str(r["name"]) for r in rows}
    finally:
        conn.close()


def _parse_expires(value: Any) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    text = str(value).strip()
    if not text:
        return None
    try:
        n = float(text)
        return int(n) if n > 0 else None
    except ValueError:
        pass
    try:
        dt = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except ValueError as exc:
        raise ManagementError("Invalid expiration time") from exc


def _parse_limit_bytes(data: dict[str, Any], existing: int) -> int:
    if "data_limit_bytes" in data and data["data_limit_bytes"] not in (None, ""):
        val = int(float(data["data_limit_bytes"]))
        return max(0, val)
    if "data_limit_gb" in data and data["data_limit_gb"] not in (None, ""):
        val = float(data["data_limit_gb"])
        if val < 0:
            raise ManagementError("Data limit cannot be negative")
        return int(val * 1024 * 1024 * 1024)
    return int(existing or 0)


def _parse_speed_kbps(data: dict[str, Any], existing: int) -> int:
    if "speed_limit_kbps" in data and data["speed_limit_kbps"] not in (None, ""):
        val = int(float(data["speed_limit_kbps"]))
        return max(0, val)
    if "speed_limit_mbps" in data and data["speed_limit_mbps"] not in (None, ""):
        val = float(data["speed_limit_mbps"])
        if val < 0:
            raise ManagementError("Speed limit cannot be negative")
        return int(val * 1000)
    return int(existing or 0)


def _normalize_assignments(db_path: str, raw: Any) -> list[tuple[int, str]]:
    if not isinstance(raw, list):
        raise ManagementError("assignments must be a list")
    pairs: dict[tuple[int, str], None] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        sid = item.get("server_id")
        if sid in (None, ""):
            continue
        try:
            sid = int(sid)
        except Exception:
            raise ManagementError("Invalid server_id in assignments")
        services = item.get("services")
        if isinstance(services, list):
            svc_list = services
        else:
            svc_list = [item.get("service")] if item.get("service") else []
        for svc in svc_list:
            svc = str(svc or "").strip().lower()
            if not svc:
                continue
            if svc in ("telegram", "mtproxy"):
                svc = "telegram_mt"
            if svc in ("telegram_web_proxy", "tproxy"):
                svc = "telegram_web"
            if svc not in PANEL_SERVICES:
                raise ManagementError("Unknown service in assignments: " + svc)
            pairs[(sid, svc)] = None
    return list(pairs.keys())


def _credential(row: Any) -> dict[str, Any]:
    try:
        cred = json.loads(row["credential_json"] or "{}")
        return cred if isinstance(cred, dict) else {}
    except Exception:
        return {}


def _assignment_rows(db_path: str, user_id: int) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM panel_user_services WHERE user_id=? ORDER BY server_id, service",
            (int(user_id),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _save_credential(db_path: str, user_id: int, server_id: int, service: str, cred: dict[str, Any]) -> None:
    conn = _connect(db_path)
    try:
        conn.execute(
            "UPDATE panel_user_services SET credential_json=?, updated_at=? WHERE user_id=? AND server_id=? AND service=?",
            (json.dumps(cred, separators=(",", ":")), int(time.time()), int(user_id), int(server_id), service),
        )
        conn.commit()
    finally:
        conn.close()


def _usage_bytes(db_path: str, user_id: int) -> int:
    """Best-effort usage for panel user from AWG activity counters (Xray not tracked yet)."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT credential_json FROM panel_user_services WHERE user_id=? AND service='awg'",
            (int(user_id),),
        ).fetchall()
        total = 0
        for row in rows:
            cred = _credential(row)
            cid = str(cred.get("client_id") or "")
            if not cid:
                continue
            try:
                peer = conn.execute(
                    "SELECT last_rx, last_tx FROM peers WHERE public_key=?",
                    (cid,),
                ).fetchone()
            except sqlite3.Error:
                peer = None
            if peer is not None:
                total += int(peer["last_rx"] or 0) + int(peer["last_tx"] or 0)
        return total
    finally:
        conn.close()


def _effective_block_reason(row: dict[str, Any], usage: int) -> str | None:
    if not int(row.get("enabled") or 0):
        return "disabled"
    exp = row.get("expires_at")
    if exp and int(exp) <= int(time.time()):
        return "expired"
    limit = int(row.get("data_limit_bytes") or 0)
    if limit > 0 and usage >= limit:
        return "data_limit"
    return None


def _public_user(db_path: str, row: dict[str, Any], jobs_map: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
    uid = int(row["id"])
    assignments_rows = _assignment_rows(db_path, uid)
    smap = _servers_map(db_path)
    usage = _usage_bytes(db_path, uid)
    block = _effective_block_reason(row, usage)
    uid_str = str(uid)
    active_job = _jobs.active_job(db_path, "user", uid_str)
    # config jobs don't lock the user, just report them per assignment
    config_jobs = []
    all_jobs = jobs_map if jobs_map is not None else {}
    for j in all_jobs.values():
        if j.get("target_type") == "config" and str(j.get("target_key", "")).endswith(":" + uid_str):
            config_jobs.append(j)
    assignments = []
    for a in assignments_rows:
        cred = _credential(a)
        service = a["service"]
        assignments.append({
            "server_id": int(a["server_id"]),
            "server_name": smap.get(int(a["server_id"]), "Server " + str(a["server_id"])),
            "service": service,
            "label": SERVICE_LABELS.get(service, service),
            "active": bool(cred.get("active")),
            "status": "active" if cred.get("active") else (cred.get("status") or "pending"),
            "blocked_reason": cred.get("blocked_reason"),
            "client_id": cred.get("client_id") or "",
        })
    if active_job:
        status = "working"
    elif block:
        status = block
    else:
        status = "active"
    return {
        "id": uid,
        "name": row["name"],
        "note": row.get("note") or "",
        "enabled": bool(row.get("enabled")),
        "expires_at": row.get("expires_at"),
        "expired": block == "expired",
        "data_limit_bytes": int(row.get("data_limit_bytes") or 0),
        "data_limit_gb": round(int(row.get("data_limit_bytes") or 0) / (1024 ** 3), 3),
        "used_bytes": usage,
        "used_gb": round(usage / (1024 ** 3), 3),
        "speed_limit_kbps": int(row.get("speed_limit_kbps") or 0),
        "speed_limit_mbps": round(int(row.get("speed_limit_kbps") or 0) / 1000, 2),
        "status": status,
        "blocked_reason": block,
        "assignments": assignments,
        "active_job": active_job or None,
        "config_jobs": config_jobs,
        "created_at": int(row.get("created_at") or 0),
        "updated_at": int(row.get("updated_at") or 0),
    }


def _job_map(db_path: str) -> dict[int, dict[str, Any]]:
    try:
        return {int(j["id"]): j for j in _jobs.list_jobs(db_path, 100)}
    except Exception:
        return {}


def list_panel_users(db_path: str) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM panel_users ORDER BY name COLLATE NOCASE, id").fetchall()
        jm = _job_map(db_path)
        return [_public_user(db_path, dict(r), jm) for r in rows]
    finally:
        conn.close()


def get_panel_user(db_path: str, user_id: int) -> dict[str, Any]:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM panel_users WHERE id=?", (int(user_id),)).fetchone()
        if row is None:
            raise ManagementError("User not found", 404)
        return _public_user(db_path, dict(row), _job_map(db_path))
    finally:
        conn.close()


def _validate_user_fields(db_path: str, data: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    name = str(data.get("name") if "name" in data else (existing or {}).get("name") or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ManagementError("Valid user name required")
    note = str(data.get("note") if "note" in data else (existing or {}).get("note") or "").strip()
    if len(note) > 500:
        raise ManagementError("Note is too long")
    enabled = bool(data.get("enabled")) if "enabled" in data else bool((existing or {}).get("enabled", 1))
    expires_at = _parse_expires(data.get("expires_at") if "expires_at" in data else (existing or {}).get("expires_at"))
    data_limit = _parse_limit_bytes(data, int((existing or {}).get("data_limit_bytes") or 0))
    speed_kbps = _parse_speed_kbps(data, int((existing or {}).get("speed_limit_kbps") or 0))
    return {
        "name": name, "note": note, "enabled": 1 if enabled else 0,
        "expires_at": expires_at, "data_limit_bytes": data_limit,
        "speed_limit_kbps": speed_kbps,
    }


def _replace_assignments(db_path: str, user_id: int, desired: list[tuple[int, str]]) -> None:
    conn = _connect(db_path)
    try:
        current = {(_r["server_id"], _r["service"]): _r["credential_json"]
                   for _r in conn.execute(
                       "SELECT server_id, service, credential_json FROM panel_user_services WHERE user_id=?",
                       (int(user_id),),
                   ).fetchall()}
        keep = set(desired)
        for (sid, svc), _ in list(current.items()):
            if (int(sid), svc) not in keep:
                conn.execute("DELETE FROM panel_user_services WHERE user_id=? AND server_id=? AND service=?",
                             (int(user_id), int(sid), svc))
        now = int(time.time())
        for sid, svc in desired:
            if (sid, svc) in current:
                continue
            conn.execute(
                "INSERT INTO panel_user_services (user_id, server_id, service, credential_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (int(user_id), int(sid), svc, "{}", now, now),
            )
        conn.commit()
    finally:
        conn.close()


def _remove_account(db_path: str, server_id: int, service: str, cred: dict[str, Any]) -> None:
    from . import servers as _servers
    cid = str(cred.get("client_id") or "")
    if service in ("awg", "xray") and cid:
        try:
            _servers.delete_user(db_path, server_id, cid, service)
        except ManagementError as exc:
            if exc.status == 404:
                return
            raise


def _ensure_account(db_path: str, user: dict[str, Any], server_id: int, service: str) -> dict[str, Any]:
    from . import servers as _servers
    if service in ("awg", "xray"):
        res = _servers.create_user(db_path, server_id, user["name"], service)
        u = res["user"]
        return {
            "client_id": u["clientId"],
            "allowed_ip": u.get("allowed_ip") or "",
            "active": True,
            "status": "active",
        }
    # Telegram proxies are shared/static server services: assignment just grants access
    if service in ("telegram_mt", "telegram_web"):
        return {"active": True, "status": "active", "shared": True}
    raise ManagementError("Unknown service " + service)


def _sync_job_runner(db_path: str, user_id: int, action: str):
    def runner(ctx: _jobs.JobContext) -> dict[str, Any]:
        if action == "delete":
            rows = _assignment_rows(db_path, user_id)
            errors: list[str] = []
            n = max(1, len(rows))
            for i, row in enumerate(rows):
                cred = _credential(row)
                if cred.get("active"):
                    try:
                        ctx.update(10 + int(65 * i / n), f"Removing {row['service']} on server {row['server_id']}…")
                        _remove_account(db_path, int(row["server_id"]), row["service"], cred)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{row['service']}@{row['server_id']}: {exc}")
                if cred:
                    cred.update({"active": False, "status": "deleted"})
                    cred.pop("client_id", None)
                    cred.pop("allowed_ip", None)
                    _save_credential(db_path, user_id, int(row["server_id"]), row["service"], cred)
            policy_sids = sorted({int(r["server_id"]) for r in rows if r["service"] in ("awg", "xray")})
            conn = _connect(db_path)
            try:
                conn.execute("DELETE FROM panel_user_services WHERE user_id=?", (int(user_id),))
                conn.execute("DELETE FROM panel_users WHERE id=?", (int(user_id),))
                conn.commit()
            finally:
                conn.close()
            if policy_sids:
                ctx.update(95, "Syncing policies after delete…")
                sync = _enforcement.sync_policies_for_servers(db_path, policy_sids)
                for sid, r in sync["results"].items():
                    if not r.get("ok"):
                        errors.append(f"policy@{sid}: {r.get('error') or 'failed'}")
            if errors:
                raise ManagementError("Delete completed with errors: " + "; ".join(errors))
            return {"deleted": True, "user_id": user_id}
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT * FROM panel_users WHERE id=?", (int(user_id),)).fetchone()
            if row is None:
                raise ManagementError("User not found", 404)
            user = dict(row)
        finally:
            conn.close()
        usage = _usage_bytes(db_path, user_id)
        block = _effective_block_reason(user, usage)
        rows = _assignment_rows(db_path, user_id)
        errors: list[str] = []
        n = max(1, len(rows))
        for i, a in enumerate(rows):
            sid = int(a["server_id"]); svc = a["service"]
            cred = _credential(a)
            pct = 5 + int(85 * i / n)
            if block:
                if cred.get("active"):
                    ctx.update(pct, f"Blocking {SERVICE_LABELS.get(svc, svc)} on server {sid} ({block})…")
                    try:
                        _remove_account(db_path, sid, svc, cred)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{svc}@{sid}: {exc}")
                cred.update({"active": False, "status": "blocked", "blocked_reason": block})
                cred.pop("client_id", None)
                cred.pop("allowed_ip", None)
                _save_credential(db_path, user_id, sid, svc, cred)
            else:
                if cred.get("active"):
                    continue
                ctx.update(pct, f"Provisioning {SERVICE_LABELS.get(svc, svc)} on server {sid}…")
                try:
                    new_cred = _ensure_account(db_path, user, sid, svc)
                    new_cred.pop("blocked_reason", None)
                    _save_credential(db_path, user_id, sid, svc, new_cred)
                except Exception as exc:  # noqa: BLE001
                    cred.update({"active": False, "status": "error", "error": str(exc)})
                    _save_credential(db_path, user_id, sid, svc, cred)
                    errors.append(f"{svc}@{sid}: {exc}")
        policy_sids = sorted({int(a["server_id"]) for a in rows if a["service"] in ("awg", "xray")})
        if policy_sids:
            ctx.update(92, "Pushing offline user policy to servers…")
            try:
                sync = _enforcement.sync_policies_for_servers(db_path, policy_sids)
                for sid, r in sync["results"].items():
                    if not r.get("ok"):
                        errors.append(f"policy@{sid}: {r.get('error') or 'failed'}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"policy push: {exc}")
        if errors:
            raise ManagementError("User sync completed with errors: " + "; ".join(errors))
        return {"user": get_panel_user(db_path, user_id), "blocked": block}
    return runner


def _start_user_sync_job(db_path: str, user_id: int, action: str) -> dict[str, Any]:
    return _jobs.start_job(
        db_path, target_type="user", target_key=str(user_id), action=action, kind="user",
        runner=_sync_job_runner(db_path, user_id, action),
    )


def create_panel_user(db_path: str, data: dict[str, Any]) -> dict[str, Any]:
    fields = _validate_user_fields(db_path, data)
    desired = _normalize_assignments(db_path, data.get("assignments") or [])
    now = int(time.time())
    conn = _connect(db_path)
    try:
        exists = conn.execute("SELECT id FROM panel_users WHERE name=?", (fields["name"],)).fetchone()
        if exists:
            raise ManagementError("A user with this name already exists", 409)
        cur = conn.execute(
            """INSERT INTO panel_users (name, note, enabled, expires_at, data_limit_bytes, speed_limit_kbps, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (fields["name"], fields["note"], fields["enabled"], fields["expires_at"],
             fields["data_limit_bytes"], fields["speed_limit_kbps"], now, now),
        )
        user_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    _replace_assignments(db_path, user_id, desired)
    job = _start_user_sync_job(db_path, user_id, "create")
    return {"user": get_panel_user(db_path, user_id), "job": job}


def update_panel_user(db_path: str, user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    _jobs.check_locked(db_path, "user", str(user_id))
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM panel_users WHERE id=?", (int(user_id),)).fetchone()
        if row is None:
            raise ManagementError("User not found", 404)
        existing = dict(row)
    finally:
        conn.close()
    fields = _validate_user_fields(db_path, data, existing)
    if fields["name"] != existing["name"]:
        conn = _connect(db_path)
        try:
            dup = conn.execute("SELECT id FROM panel_users WHERE name=? AND id<>?", (fields["name"], int(user_id))).fetchone()
            if dup:
                raise ManagementError("A user with this name already exists", 409)
        finally:
            conn.close()
    conn = _connect(db_path)
    try:
        conn.execute(
            """UPDATE panel_users SET name=?, note=?, enabled=?, expires_at=?, data_limit_bytes=?, speed_limit_kbps=?, updated_at=?
               WHERE id=?""",
            (fields["name"], fields["note"], fields["enabled"], fields["expires_at"],
             fields["data_limit_bytes"], fields["speed_limit_kbps"], int(time.time()), int(user_id)),
        )
        conn.commit()
    finally:
        conn.close()
    if "assignments" in data:
        desired = _normalize_assignments(db_path, data.get("assignments") or [])
        _replace_assignments(db_path, user_id, desired)
    job = _start_user_sync_job(db_path, user_id, "update")
    return {"user": get_panel_user(db_path, user_id), "job": job}


def delete_panel_user(db_path: str, user_id: int) -> dict[str, Any]:
    _jobs.check_locked(db_path, "user", str(user_id))
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT id FROM panel_users WHERE id=?", (int(user_id),)).fetchone()
        if row is None:
            raise ManagementError("User not found", 404)
    finally:
        conn.close()
    job = _start_user_sync_job(db_path, user_id, "delete")
    return {"job": job}


def _config_job_runner(db_path: str, user_id: int, server_id: int, service: str):
    def runner(ctx: _jobs.JobContext) -> dict[str, Any]:
        u = get_panel_user(db_path, user_id)
        if u.get("blocked_reason"):
            raise ManagementError("User is blocked: " + str(u["blocked_reason"]), 403)
        assignment = next((a for a in u["assignments"]
                           if a["server_id"] == int(server_id) and a["service"] == service), None)
        if assignment is None:
            raise ManagementError("User is not assigned to this service on this server", 404)
        if not assignment.get("active"):
            raise ManagementError("Service account is not active yet; wait for the user sync job", 409)
        ctx.update(25, f"Generating {SERVICE_LABELS.get(service, service)} config…")
        if service in ("awg", "xray"):
            from . import servers as _servers
            resp = _servers.get_user_config(db_path, int(server_id), assignment["client_id"], service)
            ctx.update(90, "Config ready")
            return {"type": "config", "service": service, "server_id": int(server_id),
                    "user": resp["user"], "config": resp["config"]}
        if service in ("telegram_mt", "telegram_web"):
            cfg = _services.get_server_service_config(db_path, int(server_id), service)
            ctx.update(90, "Link ready")
            return {"type": "links", "service": service, "server_id": int(server_id),
                    "links": cfg.get("links") or {}, "user": u}
        raise ManagementError("Unknown service")
    return runner


def get_panel_user_config_job(db_path: str, user_id: int, server_id: int, service: str) -> dict[str, Any]:
    service = str(service or "").lower()
    if service not in PANEL_SERVICES:
        raise ManagementError("Unknown service")
    key = f"{int(server_id)}:{service}:{int(user_id)}"
    _jobs.check_locked(db_path, "config", key)
    return _jobs.start_job(
        db_path, target_type="config", target_key=key, action="config", kind="config",
        runner=_config_job_runner(db_path, user_id, int(server_id), service),
    )


def reconcile_panel_users(db_path: str) -> None:
    """Periodic check: if a user is disabled/expired/over data limit (or re-enabled),
    start a sync job to add/remove their service accounts. Never duplicates active jobs."""
    conn = _connect(db_path)
    try:
        users = [dict(r) for r in conn.execute("SELECT * FROM panel_users").fetchall()]
    finally:
        conn.close()
    for user in users:
        uid = int(user["id"])
        if _jobs.active_job(db_path, "user", str(uid)):
            continue
        usage = _usage_bytes(db_path, uid)
        block = _effective_block_reason(user, usage)
        rows = _assignment_rows(db_path, uid)
        if not rows:
            continue
        should_active = block is None
        # compare active flags; pending/error rows in active state should also get synced
        needs = False
        for a in rows:
            cred = _credential(a)
            if bool(cred.get("active")) != should_active:
                needs = True
                break
            if should_active and not cred.get("active") and cred.get("status") == "pending":
                needs = True
                break
        if needs:
            try:
                _start_user_sync_job(db_path, uid, "enforce")
            except ManagementError:
                pass


def start_quota_worker(db_path: str, interval: int = 60) -> None:
    global _QUOTA_THREAD
    if _QUOTA_THREAD is not None and _QUOTA_THREAD.is_alive():
        return

    def loop() -> None:
        while not _QUOTA_STOP.wait(interval):
            try:
                reconcile_panel_users(db_path)
            except Exception:
                pass

    _QUOTA_THREAD = threading.Thread(target=loop, daemon=True, name="panel-user-quota")
    _QUOTA_THREAD.start()
