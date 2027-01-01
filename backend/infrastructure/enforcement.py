"""Install and update the server-side panel-user policy enforcer."""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

from sqlmodel import select

from . import core as _core
from . import orm
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v

ENFORCER_REMOTE_DIR = "/opt/amnezia-tower"
POLICY_PATH = ENFORCER_REMOTE_DIR + "/users.json"
STATE_PATH = ENFORCER_REMOTE_DIR + "/enforcer-state.json"
SERVICE_NAME = "amnezia-tower-enforcer.service"
TIMER_NAME = "amnezia-tower-enforcer.timer"


def _local_runtime_path() -> Path:
    return Path(__file__).resolve().with_name("enforcer_runtime.py")


def build_server_policy(db_path: str, server_id: int) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        server_row = session.get(orm.Server, int(server_id))
        if server_row is None:
            raise ManagementError("Server not found", 404)
        server = orm.row_dict(server_row)
        assignments = session.exec(
            select(orm.PanelUserService)
            .where(
                orm.PanelUserService.server_id == int(server_id),
                orm.PanelUserService.service.in_(("awg", "xray")),
            )
            .order_by(orm.PanelUserService.user_id, orm.PanelUserService.service)
        ).all()
        user_ids = sorted({int(a.user_id) for a in assignments})
        users_by_id: dict[int, Any] = {}
        if user_ids:
            for user_row in session.exec(
                select(orm.PanelUser).where(orm.PanelUser.id.in_(user_ids))
            ).all():
                users_by_id[int(user_row.id)] = user_row
        users: dict[int, dict[str, Any]] = {}
        for assignment in assignments:
            user_row = users_by_id.get(int(assignment.user_id))
            if user_row is None:
                continue
            try:
                cred = json.loads(assignment.credential_json or "{}")
            except Exception:
                cred = {}
            if not isinstance(cred, dict) or not cred.get("active"):
                continue
            cid = str(cred.get("client_id") or "")
            if not cid:
                continue
            uid = int(user_row.id)
            entry = users.setdefault(uid, {
                "id": uid,
                "name": str(user_row.name),
                "enabled": bool(user_row.enabled),
                "expires_at": user_row.expires_at,
                "data_limit_bytes": int(user_row.data_limit_bytes or 0),
                "speed_limit_kbps": int(user_row.speed_limit_kbps or 0),
                "services": {},
            })
            service = str(assignment.service)
            if service == "awg":
                managed = session.exec(
                    select(orm.ManagedClient).where(
                        orm.ManagedClient.server_id == int(server_id),
                        orm.ManagedClient.client_id == cid,
                    )
                ).first()
                entry["services"]["awg"] = {
                    "container": str(server["container"] or "amnezia-awg2"),
                    "client_id": cid,
                    "psk": str((managed.psk if managed else "") or cred.get("psk") or ""),
                    "allowed_ip": str(
                        cred.get("allowed_ip")
                        or (managed.allowed_ip if managed else "")
                        or ""
                    ),
                    "name": str((managed.name if managed else "") or user_row.name),
                }
            elif service == "xray":
                entry["services"]["xray"] = {
                    "container": str(server.get("xray_container") or "amnezia-xray"),
                    "client_id": cid,
                    "name": str(user_row.name),
                }
    return {
        "version": 1,
        "app_id": TOWER_APP_ID,
        "server_id": int(server_id),
        "generated_at": int(time.time()),
        "awg_container": str(server["container"] or "amnezia-awg2"),
        "xray_container": str(server.get("xray_container") or "amnezia-xray"),
        "users": list(users.values()),
    }


def _remote_install_script(policy: dict[str, Any], runtime_source: str, run_now: bool = True) -> str:
    policy_b64 = base64.b64encode(
        json.dumps(policy, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    script_b64 = base64.b64encode(runtime_source.encode("utf-8")).decode("ascii")
    run_line = "        $SUDO /usr/bin/env python3 /opt/amnezia-tower/user-enforcer.py >/dev/null 2>&1 || true\n" if run_now else ""
    return f'''set -eu
if [ "$(id -u)" = "0" ]; then SUDO=""; elif sudo -n true 2>/dev/null; then SUDO="sudo -n "; else echo "AMNZ: need root or passwordless sudo" >&2; exit 99; fi
$SUDO mkdir -p /opt/amnezia-tower
printf '%s' '{script_b64}' | base64 -d | $SUDO tee /opt/amnezia-tower/user-enforcer.py >/dev/null
printf '%s' '{policy_b64}' | base64 -d | $SUDO tee /opt/amnezia-tower/users.json >/dev/null
$SUDO chmod 700 /opt/amnezia-tower
$SUDO chmod 600 /opt/amnezia-tower/user-enforcer.py /opt/amnezia-tower/users.json
PY=$(command -v python3 || echo /usr/bin/python3)
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  $SUDO tee /etc/systemd/system/{SERVICE_NAME} >/dev/null <<EOF
[Unit]
Description=Amnezia Tower panel user policy enforcer
After=docker.service
Wants=docker.service

[Service]
Type=oneshot
ExecStart=$PY /opt/amnezia-tower/user-enforcer.py
Nice=10
EOF
  $SUDO tee /etc/systemd/system/{TIMER_NAME} >/dev/null <<EOF
[Unit]
Description=Run Amnezia Tower user policy enforcer every 30 seconds

[Timer]
OnBootSec=20s
OnUnitActiveSec=30s
AccuracySec=5s
Persistent=true

[Install]
WantedBy=timers.target
EOF
  $SUDO systemctl daemon-reload
  $SUDO systemctl enable {TIMER_NAME} >/dev/null 2>&1 || true
  $SUDO systemctl restart {TIMER_NAME} >/dev/null 2>&1 || $SUDO systemctl start {TIMER_NAME} >/dev/null 2>&1 || true
  echo "SYSTEMD_OK"
else
  printf '* * * * * root %s /opt/amnezia-tower/user-enforcer.py >/dev/null 2>&1\\n' "$PY" | $SUDO tee /etc/cron.d/amnezia-tower-enforcer >/dev/null
  $SUDO chmod 644 /etc/cron.d/amnezia-tower-enforcer
  echo "CRON_OK"
fi
{run_line}'''


def push_server_policy(db_path: str, server_id: int, run_now: bool = True) -> dict[str, Any]:
    from . import servers as _servers
    server = _servers.get_server(db_path, server_id)
    policy = build_server_policy(db_path, server_id)
    runtime_source = _local_runtime_path().read_text(encoding="utf-8")
    script = _remote_install_script(policy, runtime_source, run_now=run_now)
    out = _run_ssh(server, script, timeout=45)
    mode = "systemd" if "SYSTEMD_OK" in out else ("cron" if "CRON_OK" in out else "unknown")
    return {
        "ok": True,
        "server_id": int(server_id),
        "users": len(policy["users"]),
        "mode": mode,
    }


def sync_policies_for_servers(db_path: str, server_ids: list[int]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    errors: list[str] = []
    for sid in sorted({int(x) for x in server_ids if x is not None}):
        try:
            results[str(sid)] = push_server_policy(db_path, sid)
        except Exception as exc:  # noqa: BLE001
            msg = getattr(exc, "message", str(exc))
            results[str(sid)] = {"ok": False, "error": msg}
            errors.append(f"server {sid}: {msg}")
    return {"results": results, "errors": errors}


def get_local_runtime_source() -> str:
    return _local_runtime_path().read_text(encoding="utf-8")
