from __future__ import annotations
import base64, datetime, json, os, re, secrets, sqlite3, struct, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
from typing import Any
from . import core as _core
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v
from . import awg as _awg_mod
from . import xray as _xray_mod
from . import cloudflare as _cloudflare_mod
for _mod in (_awg_mod, _xray_mod, _cloudflare_mod):
    for _k, _v in vars(_mod).items():
        if not _k.startswith("__") and _k not in ("Any",):
            globals().setdefault(_k, _v)


def list_servers(db_path: str) -> list[dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM servers ORDER BY name COLLATE NOCASE, id").fetchall()
        return [_server_public(r) for r in rows]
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

def create_server(db_path: str, data: dict[str, Any]) -> dict[str, Any]:
    payload = _validate_server_payload(data)
    # Validate SSH connectivity before saving.
    payload["ssh_host"] = payload["ssh_host"]
    _run_ssh(payload, 'echo OK\n', timeout=15)
    now = int(time.time())
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            """INSERT INTO servers (name, ssh_host, ssh_port, ssh_user, ssh_password, container,
               client_endpoint_host, client_endpoint_port, client_dns,
               xray_container, xray_client_endpoint_host, xray_client_endpoint_port,
               created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                payload["name"], payload["ssh_host"], payload["ssh_port"], payload["ssh_user"],
                payload["ssh_password"], payload["container"], payload["client_endpoint_host"],
                payload["client_endpoint_port"], payload["client_dns"],
                payload["xray_container"], payload["xray_client_endpoint_host"], payload["xray_client_endpoint_port"],
                now, now,
            ),
        )
        conn.commit()
        server_id = int(cur.lastrowid)
    finally:
        conn.close()
    # Probe but don't fail server creation if container isn't installed yet.
    try:
        detail = probe_server(db_path, server_id)
        return {"server": _server_public(get_server(db_path, server_id)), "probe": detail}
    except ManagementError as exc:
        return {"server": _server_public(get_server(db_path, server_id)), "probe": {"ok": False, "error": exc.message}}

def update_server(db_path: str, server_id: int, data: dict[str, Any]) -> dict[str, Any]:
    existing = get_server(db_path, server_id)
    payload = _validate_server_payload({**existing, **data}, existing=existing)
    if data.get("ssh_password") in (None, ""):
        payload["ssh_password"] = existing["ssh_password"]
    _run_ssh(payload, 'echo OK\n', timeout=15)
    now = int(time.time())
    conn = _connect(db_path)
    try:
        conn.execute(
            """UPDATE servers SET name=?, ssh_host=?, ssh_port=?, ssh_user=?, ssh_password=?,
               container=?, client_endpoint_host=?, client_endpoint_port=?, client_dns=?,
               xray_container=?, xray_client_endpoint_host=?, xray_client_endpoint_port=?, updated_at=?
               WHERE id=?""",
            (
                payload["name"], payload["ssh_host"], payload["ssh_port"], payload["ssh_user"],
                payload["ssh_password"], payload["container"], payload["client_endpoint_host"],
                payload["client_endpoint_port"], payload["client_dns"],
                payload["xray_container"], payload["xray_client_endpoint_host"], payload["xray_client_endpoint_port"],
                now, server_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        probe_server(db_path, server_id)
    except ManagementError:
        pass
    return _server_public(get_server(db_path, server_id))

def delete_server(db_path: str, server_id: int) -> None:
    conn = _connect(db_path)
    try:
        cur = conn.execute("DELETE FROM servers WHERE id=?", (server_id,))
        conn.execute("DELETE FROM managed_clients WHERE server_id=?", (server_id,))
        conn.execute("DELETE FROM server_history WHERE server_id=?", (server_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise ManagementError("Server not found", 404)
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

def _managed_map(db_path: str, server_id: int) -> dict[str, dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM managed_clients WHERE server_id=?", (server_id,)).fetchall()
        return {r["client_id"]: dict(r) for r in rows}
    finally:
        conn.close()

def _enrich_users(server_id: int, detail: dict[str, Any], managed: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    users = []
    for u in detail.get("users", []):
        cid = u["clientId"]
        m = managed.get(cid)
        users.append({
            **u,
            "name": (m or {}).get("name") or u.get("name") or "",
            "has_config": bool(m),
        })
    return users

def server_detail(db_path: str, server_id: int) -> dict[str, Any]:
    with _lock_for(server_id):
        detail = probe_server(db_path, server_id)
        managed = _managed_map(db_path, server_id)
        detail["users"] = _enrich_users(server_id, detail, managed)
        detail.pop("raw_config", None)
        interface_public = dict(detail.get("interface_public") or {})
        interface_public.pop("HeaderProtectionKey", None)
        interface_public.pop("PrivateKey", None)
        detail["interface_public"] = interface_public
        server = get_server(db_path, server_id)
        try:
            xray_state = _probe_xray_from_server(server)
            detail["xray"] = _xray_public_state(xray_state)
        except Exception as exc:  # noqa: BLE001
            detail["xray"] = {
                "protocol": "xray", "ok": False, "status": "error",
                "error": str(exc), "container": server.get("xray_container") or "amnezia-xray",
                "container_exists": False, "users": [], "port": None,
                "endpoint_host": server.get("xray_client_endpoint_host") or server.get("ssh_host"),
                "endpoint_port": server.get("xray_client_endpoint_port"),
            }
        return detail

def list_users(db_path: str, server_id: int, protocol: str = "awg") -> list[dict[str, Any]]:
    if (protocol or "awg").lower() == "xray":
        server = get_server(db_path, server_id)
        state = _probe_xray_from_server(server)
        return state.get("users", [])
    return server_detail(db_path, server_id)["users"]

def _update_clients_table_name(clients: list[dict[str, Any]], client_id: str, name: str) -> None:
    found = False
    for c in clients:
        if c.get("clientId") == client_id:
            c["name"] = name
            found = True
    if not found:
        clients.append({"clientId": client_id, "name": name, "allowed_ips": "", "creationDate": "",
                        "dataReceived": "", "dataSent": ""})

def create_user(db_path: str, server_id: int, name: str, protocol: str = "awg") -> dict[str, Any]:
    if (protocol or "awg").lower() == "xray":
        return _create_xray_user(db_path, server_id, name)
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ManagementError("Valid user name required")
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        detail = probe_server_from_server(server)
        if not detail.get("container_exists"):
            raise ManagementError(detail.get("error") or "AWG container not found")
        parsed = detail["parsed"]
        iface = parsed["interface"]
        clients = detail.get("clients_table") or []
        server_pub = _ensure_server_public_key(server, detail)
        subnet = iface.get("Address") or "10.8.1.0/24"
        client_ip = _next_client_ip(parsed, subnet)
        priv, pub, psk = _generate_remote_keys(server)
        parsed["peers"].append({
            "PublicKey": pub,
            "PresharedKey": psk,
            "AllowedIPs": f"{client_ip}/32",
        })
        config_text = render_awg_config(parsed)
        now = int(time.time())
        creation = datetime.datetime.now().strftime("%a %b %d %H:%M:%S %Y")
        clients.append({
            "clientId": pub,
            "name": name,
            "allowed_ips": f"{client_ip}/32",
            "creationDate": creation,
            "dataReceived": "0 B",
            "dataSent": "0 B",
        })
        _write_remote_awg(server, config_text, clients)
        conn = _connect(db_path)
        try:
            conn.execute(
                """INSERT INTO managed_clients (server_id, client_id, name, allowed_ip, private_key, psk, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (server_id, pub, name, client_ip, priv, psk, now),
            )
            conn.commit()
        finally:
            conn.close()
        client = {"server_id": server_id, "client_id": pub, "name": name, "allowed_ip": client_ip,
                  "private_key": priv, "psk": psk, "created_at": now}
        config = _amnezia_client_config(server, detail, client)
        return {
            "user": {
                "clientId": pub, "name": name, "allowed_ip": client_ip,
                "allowed_ips": f"{client_ip}/32", "has_config": True,
            },
            "config": config,
        }

def get_user_config(db_path: str, server_id: int, client_id: str, protocol: str = "awg") -> dict[str, Any]:
    if (protocol or "awg").lower() == "xray":
        return _get_xray_user_config(db_path, server_id, client_id)
    server = get_server(db_path, server_id)
    managed = _managed_map(db_path, server_id)
    client = managed.get(client_id)
    if not client:
        raise ManagementError("No private key stored for this user (created outside dashboard). "
                              "Use Reset keys to generate a new config.", 409)
    detail = probe_server_from_server(server)
    if not detail.get("container_exists"):
        raise ManagementError(detail.get("error") or "AWG container not found")
    _ensure_server_public_key(server, detail)
    return {
        "user": {
            "clientId": client_id, "name": client["name"],
            "allowed_ip": client["allowed_ip"], "has_config": True,
        },
        "config": _amnezia_client_config(server, detail, client),
    }

def rename_user(db_path: str, server_id: int, client_id: str, name: str, protocol: str = "awg") -> dict[str, Any]:
    if (protocol or "awg").lower() == "xray":
        return _rename_xray_user(db_path, server_id, client_id, name)
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ManagementError("Valid user name required")
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        detail = probe_server_from_server(server)
        if not detail.get("container_exists"):
            raise ManagementError(detail.get("error") or "AWG container not found")
        clients = detail.get("clients_table") or []
        if not any(c.get("clientId") == client_id for c in clients):
            # may have legacy name from peers; add entry
            peers = detail.get("parsed", {}).get("peers", [])
            if not any(p.get("PublicKey") == client_id for p in peers):
                raise ManagementError("User not found", 404)
            clients.append({"clientId": client_id, "name": name, "allowed_ips": "", "creationDate": "",
                            "dataReceived": "", "dataSent": ""})
        else:
            _update_clients_table_name(clients, client_id, name)
        _write_remote_awg(server, render_awg_config(detail["parsed"]), clients)
        conn = _connect(db_path)
        try:
            conn.execute("UPDATE managed_clients SET name=? WHERE server_id=? AND client_id=?",
                         (name, server_id, client_id))
            conn.commit()
        finally:
            conn.close()
        return {"clientId": client_id, "name": name}

def delete_user(db_path: str, server_id: int, client_id: str, protocol: str = "awg") -> None:
    if (protocol or "awg").lower() == "xray":
        _delete_xray_user(db_path, server_id, client_id)
        return
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        detail = probe_server_from_server(server)
        if not detail.get("container_exists"):
            raise ManagementError(detail.get("error") or "AWG container not found")
        parsed = detail["parsed"]
        parsed["peers"] = [p for p in parsed.get("peers", []) if p.get("PublicKey") != client_id]
        clients = [c for c in (detail.get("clients_table") or []) if c.get("clientId") != client_id]
        _write_remote_awg(server, render_awg_config(parsed), clients)
        conn = _connect(db_path)
        try:
            conn.execute("DELETE FROM managed_clients WHERE server_id=? AND client_id=?", (server_id, client_id))
            conn.commit()
        finally:
            conn.close()

def reset_user_config(db_path: str, server_id: int, client_id: str, protocol: str = "awg") -> dict[str, Any]:
    if (protocol or "awg").lower() == "xray":
        return _reset_xray_user(db_path, server_id, client_id)
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        detail = probe_server_from_server(server)
        if not detail.get("container_exists"):
            raise ManagementError(detail.get("error") or "AWG container not found")
        parsed = detail["parsed"]
        _ensure_server_public_key(server, detail)
        target = next((p for p in parsed.get("peers", []) if p.get("PublicKey") == client_id), None)
        if target is None:
            raise ManagementError("User not found", 404)
        clients = detail.get("clients_table") or []
        old_entry = next((c for c in clients if c.get("clientId") == client_id), None)
        allowed = target.get("AllowedIPs", "")
        allowed_ip = allowed.split("/")[0].split(",")[0].strip()
        name = (old_entry or {}).get("name") or ""
        if not name:
            conn = _connect(db_path)
            try:
                row = conn.execute("SELECT name FROM managed_clients WHERE server_id=? AND client_id=?",
                                   (server_id, client_id)).fetchone()
                name = row["name"] if row else allowed_ip
            finally:
                conn.close()
        priv, pub, psk = _generate_remote_keys(server)
        target["PublicKey"] = pub
        target["PresharedKey"] = psk
        new_clients = [c for c in clients if c.get("clientId") != client_id]
        creation = (old_entry or {}).get("creationDate") or datetime.datetime.now().strftime("%a %b %d %H:%M:%S %Y")
        new_clients.append({
            "clientId": pub, "name": name, "allowed_ips": allowed, "creationDate": creation,
            "dataReceived": "0 B", "dataSent": "0 B",
        })
        _write_remote_awg(server, render_awg_config(parsed), new_clients)
        now = int(time.time())
        conn = _connect(db_path)
        try:
            conn.execute("DELETE FROM managed_clients WHERE server_id=? AND client_id=?", (server_id, client_id))
            conn.execute(
                """INSERT INTO managed_clients (server_id, client_id, name, allowed_ip, private_key, psk, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (server_id, pub, name, allowed_ip, priv, psk, now),
            )
            conn.commit()
        finally:
            conn.close()
        client = {"server_id": server_id, "client_id": pub, "name": name, "allowed_ip": allowed_ip,
                  "private_key": priv, "psk": psk, "created_at": now}
        config = _amnezia_client_config(server, detail, client)
        return {
            "user": {"clientId": pub, "name": name, "allowed_ip": allowed_ip,
                     "allowed_ips": allowed, "has_config": True},
            "config": config,
        }

def _pick_monitor_server(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM servers ORDER BY id LIMIT 1").fetchone()
    return dict(row) if row is not None else None

def has_servers(db_path: str) -> bool:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT id FROM servers ORDER BY id LIMIT 1").fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        conn.close()

def collect_remote_monitor(db_path: str) -> dict[str, Any] | None:
    """Fetch AWG dump + clientsTable from the first configured server over SSH.

    Returns None when no servers are configured yet.
    Raises ManagementError on SSH/container failure.
    """
    conn = _connect(db_path)
    try:
        server = _pick_monitor_server(conn)
    finally:
        conn.close()
    if server is None:
        return None
    script = _header().format(container=_sh_quote(server["container"])) + r'''
printf '\n::DUMP::\n'; $SUDO docker exec "$C_NAME" awg show all dump 2>&1 || true
printf '\n::CLIENTS::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/clientsTable 2>&1 || true
printf '\n::END::\n'
'''
    out = _run_ssh(server, script, timeout=20)
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in out.splitlines():
        m = re.match(r"^::([A-Z]+)::$", line.strip())
        if m:
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = m.group(1)
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    dump = sections.get("DUMP", "")
    clients_text = sections.get("CLIENTS", "")
    err = None
    if not dump.strip() or "No such container" in dump or "Error response" in dump:
        err = dump.strip() or f"Container '{server['container']}' not found"
        dump = ""
    return {
        "server_id": server["id"],
        "container": server["container"],
        "dump": dump or None,
        "clients_text": clients_text,
        "error": err,
    }
