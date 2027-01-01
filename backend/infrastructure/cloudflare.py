from __future__ import annotations
import base64, datetime, json, os, re, secrets, struct, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
from typing import Any
from sqlmodel import select

from . import core as _core
from . import orm
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v


def _lazy_probe_xray(server: dict[str, Any]) -> dict[str, Any]:
    from .xray import _probe_xray_from_server as fn
    return fn(server)


def _cloudflare_defaults() -> dict[str, Any]:
    return {
        "enabled": 0, "api_token": "", "account_id": "", "worker_name": "",
        "worker_host": "", "worker_edge_ip": "", "ws_path": "", "origin_host": "",
        "origin_port": 8080, "updated_at": 0,
    }


def _cloudflare_global(db_path: str) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        row = session.get(orm.CloudflareSetting, 1)
        if row is None:
            row = orm.CloudflareSetting(id=1)
            session.add(row)
            session.commit()
            session.refresh(row)
        return orm.row_dict(row)


def _cloudflare_ready(cfg: dict[str, Any]) -> bool:
    return bool(
        str(cfg.get("api_token") or "").strip()
        and str(cfg.get("worker_name") or "").strip()
        and str(cfg.get("worker_host") or "").strip()
        and str(cfg.get("ws_path") or "").strip()
    )


def _cloudflare_internal(db_path: str, server_id: int | None = None) -> dict[str, Any]:
    if server_id is None:
        return _cloudflare_global(db_path)
    defaults = _cloudflare_defaults()
    cfg = _service_get_config(db_path, int(server_id), "cloudflare", defaults)
    merged = dict(defaults)
    if isinstance(cfg, dict):
        merged.update(cfg)
    # Once the per-server agent has complete Worker credentials/endpoint,
    # generated Xray configs route through it automatically; there is no
    # separate "enabled" opt-in. Global settings keep their explicit flag.
    merged["enabled"] = 1 if _cloudflare_ready(merged) else 0
    merged["server_id"] = int(server_id)
    return merged


def _cloudflare_public(cfg: dict[str, Any]) -> dict[str, Any]:
    token = str(cfg.get("api_token") or "")
    ws_path = str(cfg.get("ws_path") or "")
    worker_host = str(cfg.get("worker_host") or "")
    return {
        "enabled": bool(cfg.get("enabled")),
        "has_token": bool(token),
        "token_hint": token[-4:] if token else "",
        "account_id": str(cfg.get("account_id") or ""),
        "worker_name": str(cfg.get("worker_name") or ""),
        "worker_host": worker_host,
        "worker_edge_ip": str(cfg.get("worker_edge_ip") or ""),
        "ws_path": ws_path,
        "origin_host": str(cfg.get("origin_host") or ""),
        "origin_port": int(cfg.get("origin_port") or 8080),
        "ready": _cloudflare_ready(cfg),
        "config_ready": bool(bool(cfg.get("enabled")) and worker_host and ws_path),
        "updated_at": int(cfg.get("updated_at") or 0),
    }

def get_cloudflare(db_path: str, server_id: int | None = None) -> dict[str, Any]:
    return _cloudflare_public(_cloudflare_internal(db_path, server_id))

def update_cloudflare(db_path: str, data: dict[str, Any], server_id: int | None = None) -> dict[str, Any]:
    existing = _cloudflare_internal(db_path, server_id)
    token = str(existing.get("api_token") or "")
    if data.get("clear_token"):
        token = ""
    elif data.get("api_token") not in (None, ""):
        token = str(data["api_token"]).strip()
    enabled = bool(data.get("enabled")) if "enabled" in data else bool(existing.get("enabled"))
    account_id = str(data.get("account_id") if "account_id" in data else existing.get("account_id") or "").strip()
    worker_name = str(data.get("worker_name") if "worker_name" in data else existing.get("worker_name") or "").strip()
    worker_host = _clean_host(data.get("worker_host") if "worker_host" in data else existing.get("worker_host") or "")
    worker_edge_ip = _clean_host(data.get("worker_edge_ip") if "worker_edge_ip" in data else existing.get("worker_edge_ip") or "")
    ws_path = str(data.get("ws_path") if "ws_path" in data else existing.get("ws_path") or "").strip()
    origin_host = _clean_host(data.get("origin_host") if "origin_host" in data else existing.get("origin_host") or "")
    origin_port = data.get("origin_port")
    if origin_port in (None, ""):
        origin_port = int(existing.get("origin_port") or 8080)
    else:
        origin_port = int(origin_port)
    # Accept a full workers.dev URL or hostname in the worker name field.
    if worker_name and ("://" in worker_name or ".workers.dev" in worker_name):
        wh = _clean_host(worker_name)
        if wh.endswith(".workers.dev"):
            if not worker_host:
                worker_host = wh
            worker_name = wh.split(".", 1)[0]
    if worker_host and not worker_host.endswith(".workers.dev"):
        raise AppError("Worker hostname must end with .workers.dev")
    if not account_id or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id) is None:
        if account_id:
            raise AppError("Invalid Cloudflare account ID")
    if worker_name and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", worker_name) is None:
        raise AppError("Invalid Cloudflare Worker name")
    if worker_host and not HOST_RE.match(worker_host):
        raise AppError("Invalid Cloudflare Worker hostname")
    if worker_edge_ip and not HOST_RE.match(worker_edge_ip):
        raise AppError("Invalid Cloudflare edge IP override")
    if origin_host and not HOST_RE.match(origin_host):
        raise AppError("Invalid Cloudflare origin hostname")
    if not (1 <= origin_port <= 65535):
        raise AppError("Invalid Cloudflare origin port")
    if not ws_path:
        ws_path = "/ws-" + secrets.token_hex(8)
    if not ws_path.startswith("/"):
        ws_path = "/" + ws_path
    if re.fullmatch(r"/[A-Za-z0-9._~/-]{1,128}", ws_path) is None:
        raise AppError("Invalid WebSocket path")
    now = int(time.time())
    # Per-server Cloudflare agent is auto-routed once it has a complete worker
    # configuration. This makes generated Xray/Amnezia Xray configs switch to
    # the Worker endpoint immediately after configuring/deploying the agent.
    if server_id is not None:
        enabled = bool(token and worker_name and worker_host and ws_path)
    if server_id is None:
        with orm.session_scope(db_path) as session:
            row = session.get(orm.CloudflareSetting, 1)
            if row is None:
                row = orm.CloudflareSetting(id=1)
            row.enabled = 1 if enabled else 0
            row.api_token = token
            row.account_id = account_id
            row.worker_name = worker_name
            row.worker_host = worker_host
            row.worker_edge_ip = worker_edge_ip
            row.ws_path = ws_path
            row.origin_host = origin_host
            row.origin_port = origin_port
            row.updated_at = now
            session.add(row)
            session.commit()
    else:
        cfg = {
            "enabled": 1 if enabled else 0,
            "api_token": token,
            "account_id": account_id,
            "worker_name": worker_name,
            "worker_host": worker_host,
            "worker_edge_ip": worker_edge_ip,
            "ws_path": ws_path,
            "origin_host": origin_host,
            "origin_port": origin_port,
            "updated_at": now,
        }
        _service_save_config(db_path, int(server_id), "cloudflare", cfg, enabled=enabled)
    return get_cloudflare(db_path, server_id)

def _cf_request(token: str, method: str, path: str, payload: Any = None,
                raw_data: bytes | None = None, content_type: str | None = None,
                timeout: int = 35) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    data = raw_data
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4" + path,
        data=data, headers=headers, method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {}
        errs = parsed.get("errors") or []
        msg = "; ".join(str(e.get("message") or e) for e in errs if isinstance(e, dict)) or f"Cloudflare API HTTP {exc.code}"
        raise AppError(msg, 502) from exc
    except Exception as exc:  # noqa: BLE001
        raise AppError(f"Cloudflare API request failed: {exc}", 502) from exc
    try:
        parsed = json.loads(body)
    except Exception as exc:  # noqa: BLE001
        raise AppError("Invalid Cloudflare API response", 502) from exc
    if not parsed.get("success"):
        errs = parsed.get("errors") or []
        msg = "; ".join(str(e.get("message") or e) for e in errs if isinstance(e, dict)) or "Cloudflare API error"
        raise AppError(msg, 502)
    return parsed

def _cf_resolve_account_id(token: str, account_id: str) -> str:
    if account_id:
        return account_id
    res = _cf_request(token, "GET", "/accounts")
    accounts = res.get("result") or []
    if len(accounts) == 1:
        return str(accounts[0].get("id") or "")
    if len(accounts) > 1:
        raise AppError("Multiple Cloudflare accounts found; set Account ID in Cloudflare settings")
    raise AppError("Cloudflare token cannot list accounts (missing Account:Read). Set Account ID manually and ensure the token has Account → Workers Scripts → Edit for that account.", 400)

def _cf_workers_subdomain(token: str, account_id: str) -> str:
    try:
        res = _cf_request(token, "GET", f"/accounts/{urllib.parse.quote(account_id)}/workers/subdomain")
        return str((res.get("result") or {}).get("subdomain") or "")
    except AppError:
        return ""

def _cf_deploy_worker(token: str, account_id: str, worker_name: str, js: str) -> dict[str, Any]:
    boundary = "----AmneziaDashboard" + secrets.token_hex(12)
    metadata = json.dumps({"main_module": "worker.js", "compatibility_date": "2025-01-01"})
    chunks: list[bytes] = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"metadata\"\r\nContent-Type: application/json\r\n\r\n{metadata}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"worker.js\"; filename=\"worker.js\"\r\nContent-Type: application/javascript+module\r\n\r\n".encode(),
        js.encode("utf-8"),
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    body = b"".join(chunks)
    try:
        return _cf_request(
            token, "PUT",
            f"/accounts/{urllib.parse.quote(account_id)}/workers/scripts/{urllib.parse.quote(worker_name)}",
            raw_data=body, content_type=f"multipart/form-data; boundary={boundary}",
        )
    except AppError as exc:
        msg = str(exc.message or "")
        if "access" in msg.lower() or "unauthorized" in msg.lower() or "forbidden" in msg.lower():
            msg = (
                f"{msg} — the Cloudflare API token needs Account → Workers Scripts → Edit "
                "for this account; update the token in Services → Cloudflare agent."
            )
        raise AppError(msg, getattr(exc, "status", 502)) from exc

def _cloudflare_worker_js(origin_host: str, origin_port: int, ws_path: str) -> str:
    return f'''export default {{
  async fetch(request) {{
    const url = new URL(request.url);
    if (url.pathname === "/health") {{
      return new Response("worker-ok");
    }}
    if (!url.pathname.startsWith({json.dumps(ws_path)})) {{
      return new Response("Not found", {{ status: 404 }});
    }}
    const upstream = new URL(request.url);
    upstream.protocol = "http:";
    upstream.hostname = {json.dumps(origin_host)};
    upstream.port = {json.dumps(str(int(origin_port)))};
    const headers = new Headers(request.headers);
    headers.delete("host");
    return fetch(upstream.toString(), {{
      method: request.method,
      headers: headers,
      redirect: "manual"
    }});
  }}
}};
'''

def _cloudflare_derive_origin_host(server: dict[str, Any]) -> str:
    host = str(server.get("ssh_host") or "").strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        return host.replace(".", "-") + ".sslip.io"
    return host

def _cloudflare_origin_config(clients: list[str], ws_path: str, port: int) -> dict[str, Any]:
    seen: list[str] = []
    for cid in clients:
        cid = str(cid or "").strip()
        if cid and cid not in seen:
            seen.append(cid)
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "listen": "0.0.0.0",
            "port": int(port),
            "protocol": "vless",
            "settings": {
                "clients": [{"id": cid} for cid in seen],
                "decryption": "none",
            },
            "streamSettings": {
                "network": "ws",
                "security": "none",
                "wsSettings": {"path": ws_path},
            },
        }],
        "outbounds": [{"protocol": "freedom"}],
    }

def _cloudflare_sync_origin(server: dict[str, Any], cf: dict[str, Any], clients: list[str]) -> None:
    port = int(cf.get("origin_port") or 8080)
    ws_path = str(cf.get("ws_path") or "/ws")
    cfg = _cloudflare_origin_config(clients, ws_path, port)
    cfg_b64 = base64.b64encode(json.dumps(cfg, indent=4).encode("utf-8")).decode("ascii")
    script = _header().format(container=_sh_quote("amnezia-xray-cf")) + f'''
set -e
mkdir -p /opt/amnezia/xray-cf
printf '%s' '{cfg_b64}' | base64 -d > /opt/amnezia/xray-cf/server.json
$SUDO docker rm -f amnezia-xray-cf >/dev/null 2>&1 || true
$SUDO docker run -d --name amnezia-xray-cf --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 --entrypoint xray --restart unless-stopped -p {port}:{port} -v /opt/amnezia/xray-cf:/xray:ro amnezia-xray run -c /xray/server.json >/dev/null
sleep 0.4
$SUDO docker ps --filter name=amnezia-xray-cf --format '{{{{.Status}}}}' | head -1
'''
    _run_ssh(server, script, timeout=35)

def _cloudflare_sync_origin_from_server(server: dict[str, Any], cf: dict[str, Any]) -> None:
    state = _lazy_probe_xray(server)
    if not state.get("ok"):
        raise AppError(state.get("error") or "Xray server is not available")
    clients = [str(u.get("clientId") or "") for u in state.get("users", [])]
    if not clients:
        raise AppError("No Xray users found to sync to Cloudflare origin")
    _cloudflare_sync_origin(server, cf, clients)

def _cloudflare_sync_if_enabled(db_path: str, server: dict[str, Any]) -> dict[str, Any]:
    cf = _cloudflare_internal(db_path, server.get("id"))
    if _cloudflare_ready(cf):
        stored = _service_get_config(
            db_path, int(server["id"]), "cloudflare", _cloudflare_defaults()
        )
        if not stored.get("enabled"):
            _cloudflare_update_internal(db_path, int(server["id"]), enabled=1)
            cf = _cloudflare_internal(db_path, server.get("id"))
        _cloudflare_sync_origin_from_server(server, cf)
    return cf

def _cloudflare_update_internal(db_path: str, server_id: int | None = None, **fields: Any) -> None:
    clean = {k: v for k, v in fields.items() if v is not None}
    if not clean:
        return
    if server_id is None:
        with orm.session_scope(db_path) as session:
            row = session.get(orm.CloudflareSetting, 1)
            if row is None:
                row = orm.CloudflareSetting(id=1)
                session.add(row)
            for key, value in clean.items():
                if hasattr(row, key):
                    setattr(row, key, value)
            row.updated_at = int(time.time())
            session.commit()
        return
    cf = _cloudflare_internal(db_path, int(server_id))
    cf.update(clean)
    cf["updated_at"] = int(time.time())
    _service_save_config(db_path, int(server_id), "cloudflare", cf, enabled=bool(cf.get("enabled")))


def cloudflare_deploy(db_path: str, server_id: int | None = None) -> dict[str, Any]:
    if server_id is None:
        row = _first_server_row(db_path)
        if row is None:
            raise AppError("Add a server before deploying the Cloudflare Worker", 404)
        server_id = int(row["id"])
    cf = _cloudflare_internal(db_path, int(server_id))
    token = str(cf.get("api_token") or "").strip()
    if not token:
        raise AppError("Cloudflare API token is required", 400)
    if not cf.get("worker_name"):
        raise AppError("Cloudflare Worker name/ID is required", 400)
    if not cf.get("ws_path"):
        raise AppError("Cloudflare WebSocket path is required", 400)
    from .servers import get_server
    server = get_server(db_path, int(server_id))
    state = _lazy_probe_xray(server)
    if not state.get("ok"):
        raise AppError(state.get("error") or "Xray server is not available on the server")
    clients = [str(u.get("clientId") or "") for u in state.get("users", [])]
    if not clients:
        raise AppError("No Xray users found on the server")
    origin_host = str(cf.get("origin_host") or "").strip() or _cloudflare_derive_origin_host(server)
    origin_port = int(cf.get("origin_port") or 8080)
    _cloudflare_sync_origin(server, cf, clients)
    account_id = _cf_resolve_account_id(token, str(cf.get("account_id") or "").strip())
    js = _cloudflare_worker_js(origin_host, origin_port, str(cf.get("ws_path")))
    _cf_deploy_worker(token, account_id, str(cf.get("worker_name")), js)
    worker_host = str(cf.get("worker_host") or "").strip()
    if not worker_host:
        sub = _cf_workers_subdomain(token, account_id)
        if sub:
            worker_host = f"{cf.get('worker_name')}.{sub}.workers.dev"
    _cloudflare_update_internal(
        db_path, int(server_id), enabled=1, account_id=account_id,
        origin_host=origin_host, worker_host=worker_host or None,
    )
    return {
        "ok": True,
        "server_id": int(server_id),
        "worker_name": cf.get("worker_name"),
        "worker_host": worker_host,
        "account_id": account_id,
        "origin_host": origin_host,
        "origin_port": origin_port,
        "ws_path": cf.get("ws_path"),
        "cloudflare": get_cloudflare(db_path, int(server_id)),
    }


def _cloudflare_get(url: str, timeout: int = 12) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "AmneziaDashboard/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(200).decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(200).decode("utf-8", "replace").strip()


def cloudflare_test(db_path: str, server_id: int | None = None) -> dict[str, Any]:
    cf = _cloudflare_internal(db_path, server_id)
    worker_host = str(cf.get("worker_host") or "").strip()
    if not worker_host:
        raise AppError("Set the Cloudflare Worker hostname first", 400)
    try:
        status, body = _cloudflare_get(f"https://{worker_host}/health")
    except Exception as exc:  # noqa: BLE001
        raise AppError(f"Worker health check failed: {exc}", 502) from exc
    ok = status == 200 and body == "worker-ok"
    path_status: int | None = None
    path_body = ""
    path_ok = True
    ws_path = str(cf.get("ws_path") or "").strip()
    if ok and ws_path:
        try:
            path_status, path_body = _cloudflare_get(f"https://{worker_host}{ws_path}")
        except Exception as exc:  # noqa: BLE001
            raise AppError(f"Worker WebSocket path check failed: {exc}", 502) from exc
        # A deployed Worker with a stale ws_path returns 404 "Not found".
        # A matching path reaches the origin Xray listener, which answers a
        # non-upgrade GET with 400/426.
        path_ok = path_status != 404 and path_body != "Not found"
        ok = ok and path_ok
    if ok and server_id is not None:
        _cloudflare_update_internal(db_path, int(server_id), enabled=1)
    return {
        "ok": ok, "status": status, "body": body,
        "worker_host": worker_host, "ws_path": ws_path,
        "path_ok": path_ok, "path_status": path_status, "path_body": path_body,
    }


def _cloudflare_xray_client_json(server: dict[str, Any], cf: dict[str, Any], cid: str) -> dict[str, Any]:
    worker_host = str(cf.get("worker_host") or "").strip()
    if not worker_host:
        raise AppError("Cloudflare Worker hostname is not configured")
    edge_ip = str(cf.get("worker_edge_ip") or "").strip()
    address = edge_ip or worker_host
    ws_path = str(cf.get("ws_path") or "").strip()
    if not ws_path:
        raise AppError("Cloudflare WebSocket path is not configured")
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
                    "address": address,
                    "port": 443,
                    "users": [{"encryption": "none", "id": cid}],
                }]
            },
            "streamSettings": {
                "network": "ws",
                "security": "tls",
                "tlsSettings": {
                    "serverName": worker_host,
                    "alpn": ["http/1.1"],
                    "fingerprint": "hellogolang",
                },
                "wsSettings": {"path": ws_path, "host": worker_host},
            },
        }],
    }

def _cloudflare_xray_client_config(server: dict[str, Any], cf: dict[str, Any],
                                   state: dict[str, Any], cid: str, name: str) -> dict[str, Any]:
    worker_host = str(cf.get("worker_host") or "").strip()
    ws_path = str(cf.get("ws_path") or "").strip()
    if not worker_host or not ws_path:
        raise AppError("Cloudflare Worker settings are incomplete (worker hostname + WebSocket path required)")
    connect_host = str(cf.get("worker_edge_ip") or worker_host)
    dns = str(server.get("client_dns") or "1.1.1.1, 8.8.8.8")
    dns_parts = [x.strip() for x in dns.split(",") if x.strip()]
    dns1 = dns_parts[0] if dns_parts else "1.1.1.1"
    dns2 = dns_parts[1] if len(dns_parts) > 1 else ""
    client_json = _cloudflare_xray_client_json(server, cf, cid)
    native = json.dumps(client_json, indent=2)
    compact = json.dumps(client_json, separators=(",", ":"))
    params: list[tuple[str, str]] = [
        ("encryption", "none"),
        ("security", "tls"),
        ("sni", worker_host),
        ("fp", "hellogolang"),
        ("alpn", "http/1.1"),
        ("type", "ws"),
        ("host", worker_host),
        ("path", ws_path),
    ]
    query = urllib.parse.urlencode(params)
    fragment = urllib.parse.quote(name or "", safe="")
    vless_url = f"vless://{urllib.parse.quote(cid, safe='')}@{connect_host}:443?{query}#{fragment}"
    # Amnezia import of a raw Xray config => third-party Xray container
    xray_obj = {"last_config": compact, "isThirdPartyConfig": True}
    container_name = str(server.get("xray_container") or "amnezia-xray")
    server_json: dict[str, Any] = {
        "format_version": 1,
        "description": server.get("name") or server.get("ssh_host"),
        "hostName": worker_host,
        "containers": [{"container": container_name, "xray": xray_obj}],
        "defaultContainer": container_name,
        "dns1": dns1,
    }
    if dns2:
        server_json["dns2"] = dns2
    compressed = _qcompress(json.dumps(server_json, separators=(",", ":")).encode("utf-8"))
    vpn_url = "vpn://" + base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
    qrs = _qr_payload_svgs(compressed)
    vless_qr = _qr_svg(vless_url)
    return {
        "protocol": "xray",
        "via": "cloudflare",
        "cloudflare": True,
        "native_config": native,
        "client_json": client_json,
        "vless_url": vless_url,
        "vless_qr_svg": vless_qr,
        "vpn_url": vpn_url,
        "qr_svg": qrs[0] if qrs else None,
        "qr_svgs": qrs,
        "endpoint_host": worker_host,
        "endpoint_port": 443,
        "connect_host": connect_host,
        "worker_host": worker_host,
        "worker_edge_ip": str(cf.get("worker_edge_ip") or ""),
        "ws_path": ws_path,
        "server_public_key": "",
        "short_id": "",
        "sni": worker_host,
        "flow": "",
        "fingerprint": "hellogolang",
        "security": "tls",
        "network": "ws",
        "dns": dns,
        "client_ip": "",
        "uuid": cid,
    }
