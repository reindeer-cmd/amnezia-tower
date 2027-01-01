from __future__ import annotations
import base64, datetime, json, os, re, secrets, sqlite3, struct, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
from typing import Any
from . import core as _core
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v
from . import cloudflare as _cloudflare_mod
for _k, _v in vars(_cloudflare_mod).items():
    if _k.startswith("_cloudflare") or _k in ("get_cloudflare", "update_cloudflare", "cloudflare_deploy", "cloudflare_test"):
        globals()[_k] = _v


def _parse_xray_clients_table(text: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text) if text.strip() else []
    except Exception:
        return []
    items: list[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for cid, user in data.items():
            if isinstance(user, dict):
                items.append({"clientId": str(cid), **user})
    result: list[dict[str, Any]] = []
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
            "creationDate": str(user.get("creationDate") or user.get("creation_date") or ""),
        })
    return result

def _serialize_xray_clients_table(clients: list[dict[str, Any]]) -> str:
    out: list[dict[str, Any]] = []
    for c in clients:
        cid = str(c.get("clientId") or c.get("client_id") or "").strip()
        if not cid:
            continue
        user: dict[str, Any] = {}
        name = str(c.get("name") or c.get("clientName") or "").strip()
        if name:
            user["clientName"] = name
        if c.get("creationDate"):
            user["creationDate"] = c["creationDate"]
        out.append({"clientId": cid, "userData": user})
    return json.dumps(out, indent=4)

def _xray_xhttp_defaults() -> dict[str, Any]:
    return {
        "xPadding": {"xpadding_obfs_mode": True},
        "xhttp_disable_grpc": True,
        "xhttp_disable_sse": True,
        "xmux": {
            "xmux_c_max_reuse_times_max": "0",
            "xmux_c_max_reuse_times_min": "0",
            "xmux_enabled": True,
            "xmux_h_max_request_times_max": "0",
            "xmux_h_max_request_times_min": "0",
            "xmux_h_max_reusable_secs_max": "0",
            "xmux_h_max_reusable_secs_min": "0",
            "xmux_max_concurrency_max": "0",
            "xmux_max_concurrency_min": "0",
            "xmux_max_connections_max": "0",
            "xmux_max_connections_min": "0",
        },
    }

def _xray_inbound(cfg: dict[str, Any]) -> dict[str, Any] | None:
    inbounds = cfg.get("inbounds")
    if not isinstance(inbounds, list):
        return None
    for ib in inbounds:
        if isinstance(ib, dict) and ib.get("protocol") == "vless":
            return ib
    for ib in inbounds:
        if isinstance(ib, dict):
            return ib
    return None

def _probe_xray_from_server(server: dict[str, Any]) -> dict[str, Any]:
    """Fetch Xray state over SSH. Internal keys start with '_' and are stripped for API."""
    xname = str(server.get("xray_container") or "amnezia-xray")
    script = _header().format(container=_sh_quote(xname)) + r'''
printf '\n::DOCKER::\n'; if command -v docker >/dev/null 2>&1; then $SUDO docker version --format '{{.Server.Version}}' 2>&1 || $SUDO docker --version 2>&1; else echo MISSING; fi
printf '\n::PS::\n'; $SUDO docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}' 2>&1 || true
printf '\n::CONFIG::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/server.json 2>&1 || true
printf '\n::CLIENTS::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/clientsTable 2>&1 || true
printf '\n::PUBKEY::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/xray_public.key 2>&1 || true
printf '\n::SHORTID::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/xray_short_id.key 2>&1 || true
printf '\n::UUID::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/xray_uuid.key 2>&1 || true
printf '\n::END::\n'
'''
    out = _run_ssh(server, script, timeout=25)
    sections = _parse_marked_sections(out)
    docker_raw = sections.get("DOCKER", "").strip()
    docker_ok = bool(docker_raw) and docker_raw != "MISSING" and "not found" not in docker_raw.lower()
    containers: list[dict[str, str]] = []
    for line in sections.get("PS", "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            containers.append({
                "name": parts[0], "status": parts[1],
                "image": parts[2] if len(parts) > 2 else "",
                "ports": parts[3] if len(parts) > 3 else "",
            })
    exists = any(c["name"] == xname for c in containers)
    cfg_raw = sections.get("CONFIG", "")
    cfg_error = ""
    cfg: dict[str, Any] = {}
    if exists:
        try:
            cfg = json.loads(cfg_raw)
            if not isinstance(cfg, dict):
                raise ValueError("not an object")
        except Exception as exc:
            cfg_error = f"Could not parse Xray server.json: {exc}"
    else:
        cfg_error = "Docker not installed" if not docker_ok else f"Container '{xname}' not found"
    table_text = sections.get("CLIENTS", "")
    table = _parse_xray_clients_table(table_text)
    table_by_id = {c["clientId"]: c for c in table}
    pubkey = sections.get("PUBKEY", "").strip()
    if "No such" in pubkey or "Error" in pubkey[:80] or len(pubkey) > 200:
        pubkey = ""
    short_id = sections.get("SHORTID", "").strip()
    if "No such" in short_id or "Error" in short_id[:80] or len(short_id) > 80:
        short_id = ""
    default_uuid = sections.get("UUID", "").strip()
    if "No such" in default_uuid or "Error" in default_uuid[:80] or len(default_uuid) > 80:
        default_uuid = ""

    ib = _xray_inbound(cfg) if cfg else None
    settings = ib.get("settings", {}) if isinstance(ib, dict) else {}
    clients = settings.get("clients", []) if isinstance(settings, dict) else []
    if not isinstance(clients, list):
        clients = []
    stream = ib.get("streamSettings", {}) if isinstance(ib, dict) else {}
    if not isinstance(stream, dict):
        stream = {}
    network = str(stream.get("network") or "tcp")
    security = str(stream.get("security") or "")
    reality = stream.get("realitySettings") if isinstance(stream.get("realitySettings"), dict) else {}
    tls = stream.get("tlsSettings") if isinstance(stream.get("tlsSettings"), dict) else {}
    server_names = reality.get("serverNames") or []
    short_ids = reality.get("shortIds") or []
    sni = str((server_names[0] if isinstance(server_names, list) and server_names else "")
              or reality.get("serverName") or tls.get("serverName") or "dl.google.com")
    if not short_id and isinstance(short_ids, list) and short_ids:
        short_id = str(short_ids[0])
    port = ib.get("port") if isinstance(ib, dict) else None
    try:
        port = int(port or 443)
    except Exception:
        port = 443
    flows = [str(c.get("flow") or "") for c in clients if isinstance(c, dict)]
    flow = next((f for f in flows if f), "xtls-rprx-vision" if security == "reality" else "")
    fingerprint = "firefox"
    endpoint_host = str(server.get("xray_client_endpoint_host") or server.get("ssh_host") or "")
    endpoint_port = int(server.get("xray_client_endpoint_port") or port)

    users: list[dict[str, Any]] = []
    for c in clients:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or c.get("clientId") or "").strip()
        if not cid:
            continue
        t = table_by_id.get(cid, {})
        users.append({
            "clientId": cid,
            "name": t.get("name") or "",
            "allowed_ip": "",
            "allowed_ips": "",
            "flow": str(c.get("flow") or ""),
            "creationDate": t.get("creationDate") or "",
            "has_config": True,
            "protocol": "xray",
        })

    usable = bool(cfg and ib and clients is not None)
    status = "ok" if (exists and usable and not cfg_error) else ("no_docker" if not docker_ok else "no_container")
    error = None
    if not cfg_error and exists and not usable:
        cfg_error = "Xray server.json has no usable inbound"
    if cfg_error:
        error = cfg_error
        if exists and docker_ok:
            status = "error"

    return {
        "protocol": "xray",
        "ok": bool(exists and usable and not cfg_error),
        "status": status,
        "error": error,
        "docker_installed": docker_ok,
        "containers": containers,
        "container": xname,
        "container_exists": bool(exists),
        "port": port,
        "endpoint_host": endpoint_host,
        "endpoint_port": endpoint_port,
        "server_public_key": pubkey,
        "short_id": short_id,
        "sni": sni,
        "flow": flow,
        "fingerprint": fingerprint,
        "security": security,
        "network": network,
        "default_uuid": default_uuid,
        "users": users,
        "clients_table": table,
        "_config": cfg,
        "_clients_table": table,
        "_raw_config": cfg_raw,
        "_table_text": table_text,
        "server": _server_public(server),
    }

def _xray_public_state(state: dict[str, Any]) -> dict[str, Any]:
    out = dict(state)
    for key in list(out.keys()):
        if key.startswith("_"):
            out.pop(key, None)
    out.pop("clients_table", None)
    return out

def _xray_state_for_write(server: dict[str, Any]) -> dict[str, Any]:
    state = _probe_xray_from_server(server)
    if not state.get("container_exists"):
        raise ManagementError(state.get("error") or "Xray container not found")
    if not state.get("ok"):
        raise ManagementError(state.get("error") or "Xray server config is invalid")
    cfg = state.get("_config")
    ib = _xray_inbound(cfg) if isinstance(cfg, dict) else None
    if not isinstance(ib, dict):
        raise ManagementError("Xray inbound not found")
    return state

def _xray_write_files(server: dict[str, Any], cfg: dict[str, Any], clients_table: list[dict[str, Any]],
                      restart: bool = True) -> None:
    xname = str(server.get("xray_container") or "amnezia-xray")
    cfg_b64 = base64.b64encode(json.dumps(cfg, indent=4).encode("utf-8")).decode("ascii")
    table_b64 = base64.b64encode(_serialize_xray_clients_table(clients_table).encode("utf-8")).decode("ascii")
    script = _header().format(container=_sh_quote(xname)) + f"""
printf '%s' '{cfg_b64}' | base64 -d | $SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/xray/server.json'
printf '%s' '{table_b64}' | base64 -d | $SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/xray/clientsTable'
"""
    if restart:
        script += '$SUDO docker restart "$C_NAME" >/dev/null\n'
    _run_ssh(server, script, timeout=30)

def _xray_update_table_names(table: list[dict[str, Any]], cid: str, name: str) -> None:
    found = False
    for c in table:
        if c.get("clientId") == cid:
            c["name"] = name
            found = True
    if not found:
        table.append({"clientId": cid, "name": name, "creationDate": ""})

def _xray_client_json(server: dict[str, Any], state: dict[str, Any], cid: str) -> dict[str, Any]:
    host = str(server.get("xray_client_endpoint_host") or server.get("ssh_host") or "")
    port = int(server.get("xray_client_endpoint_port") or state.get("port") or 443)
    sni = str(state.get("sni") or "dl.google.com")
    fp = str(state.get("fingerprint") or "firefox")
    security = str(state.get("security") or "reality")
    network = str(state.get("network") or "tcp")
    flow = str(state.get("flow") or "")
    if network in ("raw",):
        network = "tcp"
    if network != "tcp":
        raise ManagementError(f"Unsupported Xray transport '{network}' for dashboard config generation")
    public_key = str(state.get("server_public_key") or "")
    short_id = str(state.get("short_id") or "")
    stream: dict[str, Any] = {"network": "tcp", "security": security}
    if security == "reality":
        stream["realitySettings"] = {
            "fingerprint": fp,
            "publicKey": public_key,
            "serverName": sni,
            "shortId": short_id,
            "spiderX": "",
        }
    elif security == "tls":
        stream["tlsSettings"] = {"serverName": sni, "fingerprint": fp}
    user: dict[str, Any] = {"encryption": "none", "id": cid}
    if flow:
        user["flow"] = flow
    return {
        "inbounds": [{
            "listen": "127.0.0.1",
            "port": 10808,
            "protocol": "socks",
            "settings": {"udp": True},
        }],
        "log": {"loglevel": "error"},
        "outbounds": [{
            "protocol": "vless",
            "settings": {
                "vnext": [{
                    "address": host,
                    "port": port,
                    "users": [user],
                }]
            },
            "streamSettings": stream,
        }],
    }

def _xray_vless_url(state: dict[str, Any], name: str, cid: str,
                    endpoint_host: str | None = None, endpoint_port: int | None = None) -> str:
    host = endpoint_host or str(state.get("endpoint_host") or state.get("server", {}).get("ssh_host") or "")
    port = int(endpoint_port or state.get("endpoint_port") or state.get("port") or 443)
    security = str(state.get("security") or "reality")
    network = str(state.get("network") or "tcp")
    params: list[tuple[str, str]] = []
    if network not in ("tcp", "raw"):
        params.append(("type", network))
    params.append(("encryption", "none"))
    if security and security != "none":
        params.append(("security", security))
    flow = str(state.get("flow") or "")
    if flow and security in ("reality", "tls", "xtls"):
        params.append(("flow", flow))
    sni = str(state.get("sni") or "")
    if sni:
        params.append(("sni", sni))
    if security == "reality":
        fp = str(state.get("fingerprint") or "firefox")
        if fp:
            params.append(("fp", fp))
        if state.get("server_public_key"):
            params.append(("pbk", str(state["server_public_key"])))
        if state.get("short_id"):
            params.append(("sid", str(state["short_id"])))
    query = urllib.parse.urlencode(params)
    fragment = urllib.parse.quote(name or "", safe="")
    return f"vless://{urllib.parse.quote(cid, safe='')}@{host}:{port}?{query}#{fragment}"

def _xray_client_config(server: dict[str, Any], state: dict[str, Any], cid: str, name: str,
                        cf: dict[str, Any] | None = None) -> dict[str, Any]:
    if not state.get("ok"):
        raise ManagementError(state.get("error") or "Xray container not found")
    if isinstance(cf, dict) and cf.get("enabled"):
        return _cloudflare_xray_client_config(server, cf, state, cid, name)
    dns = str(server.get("client_dns") or "1.1.1.1, 8.8.8.8")
    dns_parts = [x.strip() for x in dns.split(",") if x.strip()]
    dns1 = dns_parts[0] if dns_parts else "1.1.1.1"
    dns2 = dns_parts[1] if len(dns_parts) > 1 else ""
    endpoint_host = str(server.get("xray_client_endpoint_host") or server.get("ssh_host") or "")
    endpoint_port = int(server.get("xray_client_endpoint_port") or state.get("port") or 443)
    client_json = _xray_client_json(server, state, cid)
    native = json.dumps(client_json, indent=2)
    compact = json.dumps(client_json, separators=(",", ":"))
    xray_container = {
        "last_config": compact,
        "port": str(endpoint_port),
        "site": str(state.get("sni") or "dl.google.com"),
        "transport_proto": "tcp",
        "xhttp": _xray_xhttp_defaults(),
        "xray_alpn": "h2",
        "xray_fingerprint": str(state.get("fingerprint") or "firefox"),
        "xray_flow": str(state.get("flow") or ""),
        "xray_security": str(state.get("security") or "reality"),
        "xray_settings_version": 2,
        "xray_sni": str(state.get("sni") or "dl.google.com"),
        "xray_transport": "raw",
    }
    container_name = str(server.get("xray_container") or "amnezia-xray")
    server_json: dict[str, Any] = {
        "format_version": 1,
        "description": server.get("name") or server.get("ssh_host"),
        "hostName": server.get("ssh_host"),
        "containers": [{"container": container_name, "xray": xray_container}],
        "defaultContainer": container_name,
        "dns1": dns1,
    }
    if dns2:
        server_json["dns2"] = dns2
    compressed = _qcompress(json.dumps(server_json, separators=(",", ":")).encode("utf-8"))
    vpn_url = "vpn://" + base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
    qrs = _qr_payload_svgs(compressed)
    vless_url = _xray_vless_url(state, name, cid, endpoint_host, endpoint_port)
    vless_qr = _qr_svg(vless_url)
    return {
        "protocol": "xray",
        "native_config": native,
        "client_json": client_json,
        "vless_url": vless_url,
        "vless_qr_svg": vless_qr,
        "vpn_url": vpn_url,
        "qr_svg": qrs[0] if qrs else None,
        "qr_svgs": qrs,
        "endpoint_host": endpoint_host,
        "endpoint_port": endpoint_port,
        "server_public_key": str(state.get("server_public_key") or ""),
        "short_id": str(state.get("short_id") or ""),
        "sni": str(state.get("sni") or ""),
        "flow": str(state.get("flow") or ""),
        "fingerprint": str(state.get("fingerprint") or "firefox"),
        "security": str(state.get("security") or "reality"),
        "network": str(state.get("network") or "tcp"),
        "dns": dns,
        "client_ip": "",
        "uuid": cid,
    }

def _xray_put_name(table: list[dict[str, Any]], cid: str, name: str, creation: str = "") -> None:
    for c in table:
        if c.get("clientId") == cid:
            c["name"] = name
            if creation and not c.get("creationDate"):
                c["creationDate"] = creation
            return
    table.append({"clientId": cid, "name": name, "creationDate": creation})

def _xray_find_client(state: dict[str, Any], cid: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    cfg = state.get("_config")
    if not isinstance(cfg, dict):
        raise ManagementError("Xray server config is invalid")
    ib = _xray_inbound(cfg)
    if not isinstance(ib, dict):
        raise ManagementError("Xray inbound not found")
    settings = ib.setdefault("settings", {})
    clients = settings.get("clients")
    if not isinstance(clients, list):
        clients = []
        settings["clients"] = clients
    target = next((c for c in clients if isinstance(c, dict) and str(c.get("id")) == cid), None)
    if target is None:
        raise ManagementError("User not found", 404)
    return cfg, target, clients

def _create_xray_user(db_path: str, server_id: int, name: str) -> dict[str, Any]:
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ManagementError("Valid user name required")
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        state = _xray_state_for_write(server)
        cfg = state["_config"]
        ib = _xray_inbound(cfg)
        settings = ib.setdefault("settings", {})
        clients = settings.get("clients")
        if not isinstance(clients, list):
            clients = []
            settings["clients"] = clients
        cid = str(uuid.uuid4())
        flow = str(state.get("flow") or "")
        if flow:
            clients.append({"flow": flow, "id": cid})
        else:
            clients.append({"id": cid})
        table = state["_clients_table"]
        creation = datetime.datetime.now().strftime("%a %b %d %H:%M:%S %Y")
        table.append({"clientId": cid, "name": name, "creationDate": creation})
        _xray_write_files(server, cfg, table, restart=True)
        cf = _cloudflare_sync_if_enabled(db_path, server)
        config = _xray_client_config(server, state, cid, name, cf)
        return {
            "user": {
                "clientId": cid, "name": name, "allowed_ip": "", "allowed_ips": "",
                "creationDate": creation, "flow": flow, "has_config": True,
                "protocol": "xray",
            },
            "config": config,
        }

def _get_xray_user_config(db_path: str, server_id: int, client_id: str) -> dict[str, Any]:
    server = get_server(db_path, server_id)
    state = _probe_xray_from_server(server)
    if not state.get("container_exists"):
        raise ManagementError(state.get("error") or "Xray container not found")
    if not state.get("ok"):
        raise ManagementError(state.get("error") or "Xray server config is invalid")
    user = next((u for u in state.get("users", []) if u["clientId"] == client_id), None)
    if user is None:
        raise ManagementError("User not found", 404)
    cf = _cloudflare_sync_if_enabled(db_path, server)
    return {
        "user": user,
        "config": _xray_client_config(server, state, client_id, user.get("name") or "", cf),
    }

def _rename_xray_user(db_path: str, server_id: int, client_id: str, name: str) -> dict[str, Any]:
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise ManagementError("Valid user name required")
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        state = _xray_state_for_write(server)
        cfg, _target, _clients = _xray_find_client(state, client_id)
        table = state["_clients_table"]
        _xray_put_name(table, client_id, name)
        _xray_write_files(server, cfg, table, restart=False)
        return {"clientId": client_id, "name": name, "protocol": "xray"}

def _delete_xray_user(db_path: str, server_id: int, client_id: str) -> None:
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        state = _xray_state_for_write(server)
        cfg, target, clients = _xray_find_client(state, client_id)
        # Remove target object from clients list (match by identity/ok)
        try:
            clients.remove(target)
        except ValueError:
            clients[:] = [c for c in clients if not (isinstance(c, dict) and str(c.get("id")) == client_id)]
        table = [c for c in state["_clients_table"] if c.get("clientId") != client_id]
        _xray_write_files(server, cfg, table, restart=True)
        _cloudflare_sync_if_enabled(db_path, server)

def _reset_xray_user(db_path: str, server_id: int, client_id: str) -> dict[str, Any]:
    with _lock_for(server_id):
        server = get_server(db_path, server_id)
        state = _xray_state_for_write(server)
        cfg, target, _clients = _xray_find_client(state, client_id)
        table = state["_clients_table"]
        old_entry = next((c for c in table if c.get("clientId") == client_id), None)
        name = (old_entry or {}).get("name") or ""
        creation = (old_entry or {}).get("creationDate") or datetime.datetime.now().strftime("%a %b %d %H:%M:%S %Y")
        new_id = str(uuid.uuid4())
        target["id"] = new_id
        new_table = [c for c in table if c.get("clientId") != client_id]
        new_table.append({"clientId": new_id, "name": name, "creationDate": creation})
        _xray_write_files(server, cfg, new_table, restart=True)
        cf = _cloudflare_sync_if_enabled(db_path, server)
        config = _xray_client_config(server, state, new_id, name, cf)
        return {
            "user": {
                "clientId": new_id, "name": name, "allowed_ip": "", "allowed_ips": "",
                "creationDate": creation, "flow": str(state.get("flow") or ""),
                "has_config": True, "protocol": "xray",
            },
            "config": config,
        }
