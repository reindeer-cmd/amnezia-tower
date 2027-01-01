from __future__ import annotations
import base64, datetime, json, os, re, secrets, struct, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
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

XRAY_DEFAULT_RELEASE = "v26.10.31"
XRAY_DEFAULT_PORT = 443
XRAY_DEFAULT_SITE = "dl.google.com"
XRAY_DEFAULT_FINGERPRINT = "firefox"
XRAY_DEFAULT_ALPN = "h2"
XRAY_DEFAULT_XHTTP_HOST = "www.googletagmanager.com"
XRAY_DEFAULT_XHTTP_PATH = "/"
XRAY_DEFAULT_XHTTP_MODE = "stream-one"
XRAY_DEFAULT_XHTTP_UPLINK_METHOD = "POST"
XRAY_DEFAULT_MKCP_TTI = "50"
XRAY_DEFAULT_MKCP_MTU = "1350"
XRAY_DEFAULT_MKCP_UPLINK = "5"
XRAY_DEFAULT_MKCP_DOWNLINK = "20"
XRAY_DEFAULT_MKCP_CWND = "1"
XRAY_TRANSPORTS = ("raw", "xhttp", "mkcp")
XRAY_SECURITIES = ("reality", "tls", "none")
XRAY_FLOWS = ("", "xtls-rprx-vision", "xtls-rprx-vision-udp443")
XRAY_FINGERPRINTS = ("chrome", "firefox", "safari", "ios", "android", "edge", "360", "qq", "random")
XRAY_ALPNS = ("h2", "http/1.1", "h2,http/1.1")
XRAY_XHTTP_MODES = ("auto", "packet-up", "stream-up", "stream-one")
XRAY_XHTTP_UPLINK_METHODS = ("POST", "PUT", "PATCH")
_RELEASE_RE = re.compile(r"^v\d{2}\.\d{2}\.\d{2}$")
_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$")


def xray_config_defaults() -> dict[str, Any]:
    return {
        "release": XRAY_DEFAULT_RELEASE,
        "port": XRAY_DEFAULT_PORT,
        "transport": "raw",
        "security": "reality",
        "flow": "xtls-rprx-vision",
        "sni": XRAY_DEFAULT_SITE,
        "fingerprint": XRAY_DEFAULT_FINGERPRINT,
        "alpn": XRAY_DEFAULT_ALPN,
        "xhttp_mode": XRAY_DEFAULT_XHTTP_MODE,
        "xhttp_host": XRAY_DEFAULT_XHTTP_HOST,
        "xhttp_path": XRAY_DEFAULT_XHTTP_PATH,
        "xhttp_uplink_method": XRAY_DEFAULT_XHTTP_UPLINK_METHOD,
        "xhttp_disable_grpc": True,
        "xhttp_disable_sse": True,
        "mkcp_tti": XRAY_DEFAULT_MKCP_TTI,
        "mkcp_mtu": XRAY_DEFAULT_MKCP_MTU,
        "mkcp_uplink_capacity": XRAY_DEFAULT_MKCP_UPLINK,
        "mkcp_downlink_capacity": XRAY_DEFAULT_MKCP_DOWNLINK,
        "mkcp_cwnd_multiplier": XRAY_DEFAULT_MKCP_CWND,
        "mkcp_max_sending_window": "",
    }


def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _int_in_range(value: Any, default: int, lo: int, hi: int, label: str) -> int:
    if value in (None, ""):
        value = default
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise AppError(f"{label} must be an integer") from exc
    if not (lo <= number <= hi):
        raise AppError(f"{label} must be between {lo} and {hi}")
    return number


def _normalize_alpn(value: Any) -> str:
    raw = str(value or XRAY_DEFAULT_ALPN).strip()
    items: list[str] = []
    for part in raw.split(","):
        entry = part.strip()
        if not entry:
            continue
        low = entry.lower()
        if low in ("http/2", "h2"):
            entry = "h2"
        elif low in ("http/1.1",):
            entry = "http/1.1"
        else:
            raise AppError("ALPN must be h2, http/1.1 or h2,http/1.1")
        if entry not in items:
            items.append(entry)
    if not items:
        return XRAY_DEFAULT_ALPN
    result = ",".join(items)
    if result not in XRAY_ALPNS:
        raise AppError("ALPN must be h2, http/1.1 or h2,http/1.1")
    return result


def normalize_xray_config(data: dict[str, Any] | None, base: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = xray_config_defaults()
    if isinstance(base, dict):
        for key in cfg:
            if key in base and base[key] is not None:
                cfg[key] = base[key]
    if isinstance(data, dict):
        for key in cfg:
            if key in data and data[key] is not None:
                cfg[key] = data[key]

    release = str(cfg.get("release") or XRAY_DEFAULT_RELEASE).strip()
    if not _RELEASE_RE.match(release):
        raise AppError("Xray release must look like v26.10.31")
    cfg["release"] = release

    cfg["port"] = _int_in_range(cfg.get("port"), XRAY_DEFAULT_PORT, 1, 65535, "Xray port")

    transport = str(cfg.get("transport") or "raw").strip().lower()
    transport = {"tcp": "raw", "kcp": "mkcp"}.get(transport, transport)
    if transport not in XRAY_TRANSPORTS:
        raise AppError("Xray transport must be raw, xhttp or mkcp")
    cfg["transport"] = transport

    security = str(cfg.get("security") or "reality").strip().lower()
    if security not in XRAY_SECURITIES:
        raise AppError("Xray security must be reality, tls or none")
    if transport == "mkcp" and security == "reality":
        raise AppError("REALITY is not supported with mKCP transport; use none or tls")
    cfg["security"] = security

    flow = str(cfg.get("flow") or "").strip()
    if flow not in XRAY_FLOWS:
        raise AppError("Xray flow must be empty, xtls-rprx-vision or xtls-rprx-vision-udp443")
    if not (transport == "raw" and security in ("reality", "tls")):
        flow = ""
    cfg["flow"] = flow

    sni = str(cfg.get("sni") or XRAY_DEFAULT_SITE).strip()
    if not sni:
        sni = XRAY_DEFAULT_SITE
    if not _HOST_RE.match(sni):
        raise AppError("Xray SNI/site must be a valid hostname or IP address")
    cfg["sni"] = sni

    fingerprint = str(cfg.get("fingerprint") or XRAY_DEFAULT_FINGERPRINT).strip().lower()
    if fingerprint not in XRAY_FINGERPRINTS:
        raise AppError("Unknown Xray fingerprint")
    cfg["fingerprint"] = fingerprint
    cfg["alpn"] = _normalize_alpn(cfg.get("alpn"))

    mode = str(cfg.get("xhttp_mode") or XRAY_DEFAULT_XHTTP_MODE).strip().lower()
    mode_map = {"packet_up": "packet-up", "stream_up": "stream-up", "stream_one": "stream-one"}
    mode = mode_map.get(mode, mode)
    if mode not in XRAY_XHTTP_MODES:
        raise AppError("Xhttp mode must be auto, packet-up, stream-up or stream-one")
    cfg["xhttp_mode"] = mode

    xhost = str(cfg.get("xhttp_host") or XRAY_DEFAULT_XHTTP_HOST).strip()
    if not xhost:
        xhost = XRAY_DEFAULT_XHTTP_HOST
    if not _HOST_RE.match(xhost):
        raise AppError("Xhttp host must be a valid hostname or IP address")
    cfg["xhttp_host"] = xhost

    xpath = str(cfg.get("xhttp_path") or XRAY_DEFAULT_XHTTP_PATH).strip() or XRAY_DEFAULT_XHTTP_PATH
    if not xpath.startswith("/"):
        xpath = "/" + xpath
    if len(xpath) > 255 or any(ch.isspace() or ord(ch) < 32 for ch in xpath):
        raise AppError("Xhttp path must be a valid URL path")
    cfg["xhttp_path"] = xpath

    method = str(cfg.get("xhttp_uplink_method") or XRAY_DEFAULT_XHTTP_UPLINK_METHOD).strip().upper()
    if method not in XRAY_XHTTP_UPLINK_METHODS:
        raise AppError("Xhttp uplink method must be POST, PUT or PATCH")
    cfg["xhttp_uplink_method"] = method
    cfg["xhttp_disable_grpc"] = _coerce_bool(cfg.get("xhttp_disable_grpc"), True)
    cfg["xhttp_disable_sse"] = _coerce_bool(cfg.get("xhttp_disable_sse"), True)

    cfg["mkcp_tti"] = str(_int_in_range(cfg.get("mkcp_tti"), int(XRAY_DEFAULT_MKCP_TTI), 10, 100, "mKCP TTI"))
    mtu = _int_in_range(cfg.get("mkcp_mtu"), int(XRAY_DEFAULT_MKCP_MTU), 576, 1460, "mKCP MTU")
    cfg["mkcp_mtu"] = str(mtu)
    cfg["mkcp_uplink_capacity"] = str(_int_in_range(
        cfg.get("mkcp_uplink_capacity"), int(XRAY_DEFAULT_MKCP_UPLINK), 0, 2147483647, "mKCP uplink capacity"
    ))
    cfg["mkcp_downlink_capacity"] = str(_int_in_range(
        cfg.get("mkcp_downlink_capacity"), int(XRAY_DEFAULT_MKCP_DOWNLINK), 0, 2147483647, "mKCP downlink capacity"
    ))
    cfg["mkcp_cwnd_multiplier"] = str(_int_in_range(
        cfg.get("mkcp_cwnd_multiplier"), int(XRAY_DEFAULT_MKCP_CWND), 1, 2147483647, "mKCP cwnd multiplier"
    ))
    max_window_raw = cfg.get("mkcp_max_sending_window")
    if max_window_raw in (None, ""):
        cfg["mkcp_max_sending_window"] = ""
    else:
        max_window = _int_in_range(max_window_raw, mtu, mtu, 2147483647, "mKCP max sending window")
        cfg["mkcp_max_sending_window"] = str(max_window)
    return cfg


def get_xray_config(db_path: str, server_id: int) -> dict[str, Any]:
    defaults = xray_config_defaults()
    stored = _service_get_config(db_path, int(server_id), "xray", defaults)
    return normalize_xray_config(stored)


def update_xray_config(db_path: str, server_id: int, data: dict[str, Any]) -> dict[str, Any]:
    existing = get_xray_config(db_path, server_id)
    updated = normalize_xray_config(data, base=existing)
    _service_save_config(db_path, server_id, "xray", updated)
    return updated


def _xray_effective_server_flow(cfg: dict[str, Any]) -> str:
    transport = str(cfg.get("transport") or "raw").lower()
    security = str(cfg.get("security") or "reality").lower()
    if transport != "raw" or security not in ("reality", "tls"):
        return ""
    flow = str(cfg.get("flow") or "")
    return flow[:-len("-udp443")] if flow.endswith("-udp443") else flow


def _xray_effective_security(cfg: dict[str, Any]) -> str:
    transport = str(cfg.get("transport") or "raw").lower()
    security = str(cfg.get("security") or "reality").lower()
    if transport == "mkcp" and security == "reality":
        return "none"
    return security


def _xray_alpn_values(value: Any) -> list[str]:
    normalized = _normalize_alpn(value)
    return [item.strip() for item in normalized.split(",") if item.strip()]


def build_xray_server_config(
    cfg: dict[str, Any],
    keys: dict[str, str],
    existing_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an Amnezia-compatible Xray server.json from service config."""
    transport = str(cfg.get("transport") or "raw")
    security = _xray_effective_security(cfg)
    sni = str(cfg.get("sni") or XRAY_DEFAULT_SITE)
    server_flow = _xray_effective_server_flow(cfg)

    clients: list[dict[str, Any]] = []
    if isinstance(existing_cfg, dict):
        old_ib = _xray_inbound(existing_cfg)
        old_settings = old_ib.get("settings") if isinstance(old_ib, dict) else {}
        old_clients = old_settings.get("clients") if isinstance(old_settings, dict) else []
        if isinstance(old_clients, list):
            for client in old_clients:
                if not isinstance(client, dict):
                    continue
                cid = str(client.get("id") or "").strip()
                if not cid:
                    continue
                updated_client = dict(client)
                if server_flow:
                    updated_client["flow"] = server_flow
                else:
                    updated_client.pop("flow", None)
                clients.append(updated_client)
    if not clients:
        fallback_id = str(keys.get("uuid") or "").strip()
        if not fallback_id:
            raise AppError("Xray UUID key is missing")
        client = {"id": fallback_id}
        if server_flow:
            client["flow"] = server_flow
        clients.append(client)

    stream: dict[str, Any] = {
        "network": {"raw": "tcp", "xhttp": "xhttp", "mkcp": "kcp"}.get(transport, "tcp"),
        "security": security,
    }
    if security == "reality":
        stream["realitySettings"] = {
            "dest": f"{sni}:443",
            "serverNames": [sni],
            "privateKey": str(keys.get("private_key") or ""),
            "shortIds": [str(keys.get("short_id") or "")],
        }
    elif security == "tls":
        stream["tlsSettings"] = {
            "serverName": sni,
            "alpn": _xray_alpn_values(cfg.get("alpn")),
            "certificates": [{
                "certificateFile": "/opt/amnezia/xray/tls_cert.pem",
                "keyFile": "/opt/amnezia/xray/tls_key.pem",
            }],
        }

    if transport == "xhttp":
        xhttp: dict[str, Any] = {
            "host": str(cfg.get("xhttp_host") or XRAY_DEFAULT_XHTTP_HOST),
            "path": str(cfg.get("xhttp_path") or XRAY_DEFAULT_XHTTP_PATH),
            "mode": str(cfg.get("xhttp_mode") or XRAY_DEFAULT_XHTTP_MODE),
            "xPaddingObfsMode": True,
            "xPaddingBytes": "100-1000",
            "xPaddingKey": "x_padding",
            "xPaddingHeader": "X-Padding",
            "xPaddingPlacement": "cookie",
            "xPaddingMethod": "repeat-x",
        }
        if _coerce_bool(cfg.get("xhttp_disable_grpc"), True):
            xhttp["noGRPCHeader"] = True
        if _coerce_bool(cfg.get("xhttp_disable_sse"), True):
            xhttp["noSSEHeader"] = True
        stream["xhttpSettings"] = xhttp
    elif transport == "mkcp":
        kcp: dict[str, Any] = {
            "tti": int(str(cfg.get("mkcp_tti") or XRAY_DEFAULT_MKCP_TTI)),
            "mtu": int(str(cfg.get("mkcp_mtu") or XRAY_DEFAULT_MKCP_MTU)),
            "uplinkCapacity": int(str(cfg.get("mkcp_uplink_capacity") or XRAY_DEFAULT_MKCP_UPLINK)),
            "downlinkCapacity": int(str(cfg.get("mkcp_downlink_capacity") or XRAY_DEFAULT_MKCP_DOWNLINK)),
            "cwndMultiplier": int(str(cfg.get("mkcp_cwnd_multiplier") or XRAY_DEFAULT_MKCP_CWND)),
        }
        max_window = str(cfg.get("mkcp_max_sending_window") or "").strip()
        if max_window:
            kcp["maxSendingWindow"] = int(max_window)
        stream["kcpSettings"] = kcp

    inbound = {
        "port": int(cfg.get("port") or XRAY_DEFAULT_PORT),
        "protocol": "vless",
        "settings": {
            "clients": clients,
            "decryption": "none",
        },
        "streamSettings": stream,
    }
    allow_dns = {
        "action": "allow",
        "network": "tcp,udp",
        "port": "53",
        "ip": ["172.29.172.254"],
    }
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [inbound],
        "outbounds": [{
            "protocol": "freedom",
            "settings": {"finalRules": [allow_dns]},
        }],
    }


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
printf '\n::TLSFP::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/xray/tls_fingerprint 2>&1 || true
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
    tls_fingerprint = sections.get("TLSFP", "").strip()
    if "No such" in tls_fingerprint or "Error" in tls_fingerprint[:80] or len(tls_fingerprint) > 128:
        tls_fingerprint = ""

    ib = _xray_inbound(cfg) if cfg else None
    settings = ib.get("settings", {}) if isinstance(ib, dict) else {}
    clients = settings.get("clients", []) if isinstance(settings, dict) else []
    if not isinstance(clients, list):
        clients = []
    stream = ib.get("streamSettings", {}) if isinstance(ib, dict) else {}
    if not isinstance(stream, dict):
        stream = {}
    network = str(stream.get("network") or "tcp")
    transport = "xhttp" if network == "xhttp" else ("mkcp" if network in ("kcp", "mkcp") else "raw")
    security = str(stream.get("security") or "")
    reality = stream.get("realitySettings") if isinstance(stream.get("realitySettings"), dict) else {}
    tls = stream.get("tlsSettings") if isinstance(stream.get("tlsSettings"), dict) else {}
    xhttp = stream.get("xhttpSettings") if isinstance(stream.get("xhttpSettings"), dict) else {}
    kcp = stream.get("kcpSettings") if isinstance(stream.get("kcpSettings"), dict) else {}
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
    fingerprint = str(reality.get("fingerprint") or XRAY_DEFAULT_FINGERPRINT)
    alpn_values = tls.get("alpn") if isinstance(tls.get("alpn"), list) else []
    alpn = ",".join(str(a) for a in alpn_values) if alpn_values else XRAY_DEFAULT_ALPN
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
        "transport": transport,
        "alpn": alpn,
        "tls_fingerprint": tls_fingerprint,
        "xhttp_mode": str(xhttp.get("mode") or "auto"),
        "xhttp_host": str(xhttp.get("host") or XRAY_DEFAULT_XHTTP_HOST),
        "xhttp_path": str(xhttp.get("path") or XRAY_DEFAULT_XHTTP_PATH),
        "xhttp_disable_grpc": bool(xhttp.get("noGRPCHeader")),
        "xhttp_disable_sse": bool(xhttp.get("noSSEHeader")),
        "mkcp_tti": str(kcp.get("tti") or XRAY_DEFAULT_MKCP_TTI),
        "mkcp_mtu": str(kcp.get("mtu") or XRAY_DEFAULT_MKCP_MTU),
        "mkcp_uplink_capacity": str(kcp.get("uplinkCapacity") or XRAY_DEFAULT_MKCP_UPLINK),
        "mkcp_downlink_capacity": str(kcp.get("downlinkCapacity") or XRAY_DEFAULT_MKCP_DOWNLINK),
        "mkcp_cwnd_multiplier": str(kcp.get("cwndMultiplier") or XRAY_DEFAULT_MKCP_CWND),
        "mkcp_max_sending_window": str(kcp.get("maxSendingWindow") or ""),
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
        raise AppError(state.get("error") or "Xray container not found")
    if not state.get("ok"):
        raise AppError(state.get("error") or "Xray server config is invalid")
    cfg = state.get("_config")
    ib = _xray_inbound(cfg) if isinstance(cfg, dict) else None
    if not isinstance(ib, dict):
        raise AppError("Xray inbound not found")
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

def _xray_client_settings(state: dict[str, Any], service_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = service_cfg if isinstance(service_cfg, dict) else {}
    network = str(state.get("network") or "tcp").lower()
    transport = str(state.get("transport") or "").lower()
    if transport not in XRAY_TRANSPORTS:
        if network == "xhttp":
            transport = "xhttp"
        elif network in ("kcp", "mkcp"):
            transport = "mkcp"
        else:
            transport = "raw"
    security = str(state.get("security") or cfg.get("security") or "reality").strip().lower()
    if security not in XRAY_SECURITIES:
        security = "reality"
    if transport == "mkcp" and security == "reality":
        security = "none"
    sni = str(state.get("sni") or cfg.get("sni") or XRAY_DEFAULT_SITE)
    state_flow = str(state.get("flow") or "")
    cfg_flow = str(cfg.get("flow") or "")
    flow = state_flow
    if cfg_flow and cfg_flow.removesuffix("-udp443") == state_flow:
        flow = cfg_flow
    if transport != "raw" or security not in ("reality", "tls"):
        flow = ""
    fingerprint = str(cfg.get("fingerprint") or state.get("fingerprint") or XRAY_DEFAULT_FINGERPRINT)
    if fingerprint not in XRAY_FINGERPRINTS:
        fingerprint = XRAY_DEFAULT_FINGERPRINT
    if security == "tls":
        alpn = str(state.get("alpn") or cfg.get("alpn") or XRAY_DEFAULT_ALPN)
    else:
        alpn = str(cfg.get("alpn") or state.get("alpn") or XRAY_DEFAULT_ALPN)
    if alpn not in XRAY_ALPNS:
        alpn = XRAY_DEFAULT_ALPN
    xhttp_mode = str(state.get("xhttp_mode") or cfg.get("xhttp_mode") or XRAY_DEFAULT_XHTTP_MODE).lower()
    if xhttp_mode not in XRAY_XHTTP_MODES:
        xhttp_mode = XRAY_DEFAULT_XHTTP_MODE
    xhttp_host = str(state.get("xhttp_host") or cfg.get("xhttp_host") or XRAY_DEFAULT_XHTTP_HOST)
    xhttp_path = str(state.get("xhttp_path") or cfg.get("xhttp_path") or XRAY_DEFAULT_XHTTP_PATH)
    xhttp_disable_grpc = _coerce_bool(
        state.get("xhttp_disable_grpc") if "xhttp_disable_grpc" in state else cfg.get("xhttp_disable_grpc"), True
    )
    xhttp_disable_sse = _coerce_bool(
        state.get("xhttp_disable_sse") if "xhttp_disable_sse" in state else cfg.get("xhttp_disable_sse"), True
    )
    return {
        "transport": transport,
        "security": security,
        "sni": sni,
        "flow": flow,
        "fingerprint": fingerprint,
        "alpn": alpn,
        "xhttp_mode": xhttp_mode,
        "xhttp_host": xhttp_host,
        "xhttp_path": xhttp_path,
        "xhttp_uplink_method": str(cfg.get("xhttp_uplink_method") or XRAY_DEFAULT_XHTTP_UPLINK_METHOD),
        "xhttp_disable_grpc": xhttp_disable_grpc,
        "xhttp_disable_sse": xhttp_disable_sse,
        "mkcp_tti": str(state.get("mkcp_tti") or cfg.get("mkcp_tti") or XRAY_DEFAULT_MKCP_TTI),
        "mkcp_mtu": str(state.get("mkcp_mtu") or cfg.get("mkcp_mtu") or XRAY_DEFAULT_MKCP_MTU),
        "mkcp_uplink_capacity": str(state.get("mkcp_uplink_capacity") or cfg.get("mkcp_uplink_capacity") or XRAY_DEFAULT_MKCP_UPLINK),
        "mkcp_downlink_capacity": str(state.get("mkcp_downlink_capacity") or cfg.get("mkcp_downlink_capacity") or XRAY_DEFAULT_MKCP_DOWNLINK),
        "mkcp_cwnd_multiplier": str(state.get("mkcp_cwnd_multiplier") or cfg.get("mkcp_cwnd_multiplier") or XRAY_DEFAULT_MKCP_CWND),
        "mkcp_max_sending_window": str(state.get("mkcp_max_sending_window") or cfg.get("mkcp_max_sending_window") or ""),
        "tls_fingerprint": str(state.get("tls_fingerprint") or ""),
    }


def _xray_xhttp_settings(settings: dict[str, Any]) -> dict[str, Any]:
    xo: dict[str, Any] = {
        "host": settings["xhttp_host"],
        "path": settings["xhttp_path"],
        "mode": settings["xhttp_mode"],
    }
    if settings["xhttp_disable_grpc"]:
        xo["noGRPCHeader"] = True
    if settings["xhttp_disable_sse"]:
        xo["noSSEHeader"] = True
    xo["xPaddingObfsMode"] = True
    xo["xPaddingBytes"] = "100-1000"
    xo["xPaddingKey"] = "x_padding"
    xo["xPaddingHeader"] = "X-Padding"
    xo["xPaddingPlacement"] = "cookie"
    xo["xPaddingMethod"] = "repeat-x"
    if settings["xhttp_uplink_method"]:
        xo["uplinkHTTPMethod"] = settings["xhttp_uplink_method"]
    return xo


def _xray_client_json(
    server: dict[str, Any],
    state: dict[str, Any],
    cid: str,
    service_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    host = str(server.get("xray_client_endpoint_host") or server.get("ssh_host") or "")
    port = int(server.get("xray_client_endpoint_port") or state.get("port") or 443)
    settings = _xray_client_settings(state, service_cfg)
    security = settings["security"]
    transport = settings["transport"]
    stream: dict[str, Any] = {
        "network": {"raw": "tcp", "xhttp": "xhttp", "mkcp": "kcp"}[transport],
        "security": security,
    }
    if security == "reality":
        stream["realitySettings"] = {
            "fingerprint": settings["fingerprint"],
            "publicKey": str(state.get("server_public_key") or ""),
            "serverName": settings["sni"],
            "shortId": str(state.get("short_id") or ""),
            "spiderX": "",
        }
    elif security == "tls":
        tls_settings: dict[str, Any] = {
            "serverName": settings["sni"],
            "fingerprint": settings["fingerprint"],
            "alpn": _xray_alpn_values(settings["alpn"]),
        }
        if settings["tls_fingerprint"]:
            tls_settings["pinnedPeerCertSha256"] = settings["tls_fingerprint"]
        stream["tlsSettings"] = tls_settings
    if transport == "xhttp":
        stream["xhttpSettings"] = _xray_xhttp_settings(settings)
    elif transport == "mkcp":
        kcp: dict[str, Any] = {
            "tti": int(settings["mkcp_tti"]),
            "mtu": int(settings["mkcp_mtu"]),
            "uplinkCapacity": int(settings["mkcp_uplink_capacity"]),
            "downlinkCapacity": int(settings["mkcp_downlink_capacity"]),
            "cwndMultiplier": int(settings["mkcp_cwnd_multiplier"]),
        }
        if settings["mkcp_max_sending_window"]:
            kcp["maxSendingWindow"] = int(settings["mkcp_max_sending_window"])
        stream["kcpSettings"] = kcp
    user: dict[str, Any] = {"encryption": "none", "id": cid}
    if settings["flow"]:
        user["flow"] = settings["flow"]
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

def _xray_vless_url(
    state: dict[str, Any],
    name: str,
    cid: str,
    endpoint_host: str | None = None,
    endpoint_port: int | None = None,
    service_cfg: dict[str, Any] | None = None,
) -> str:
    settings = _xray_client_settings(state, service_cfg)
    host = endpoint_host or str(state.get("endpoint_host") or state.get("server", {}).get("ssh_host") or "")
    port = int(endpoint_port or state.get("endpoint_port") or state.get("port") or 443)
    security = settings["security"]
    transport = settings["transport"]
    params: list[tuple[str, str]] = []
    if transport == "xhttp":
        params.extend([
            ("type", "xhttp"),
            ("host", settings["xhttp_host"]),
            ("path", settings["xhttp_path"]),
            ("mode", settings["xhttp_mode"]),
        ])
    elif transport == "mkcp":
        params.extend([
            ("type", "kcp"),
            ("headerType", "none"),
        ])
    params.append(("encryption", "none"))
    if security and security != "none":
        params.append(("security", security))
    if settings["flow"] and security in ("reality", "tls", "xtls"):
        params.append(("flow", settings["flow"]))
    if settings["sni"]:
        params.append(("sni", settings["sni"]))
    if security == "reality":
        fp = settings["fingerprint"]
        if fp:
            params.append(("fp", fp))
        if state.get("server_public_key"):
            params.append(("pbk", str(state["server_public_key"])))
        if state.get("short_id"):
            params.append(("sid", str(state["short_id"])))
    elif security == "tls":
        if settings["fingerprint"]:
            params.append(("fp", settings["fingerprint"]))
        if settings["alpn"]:
            params.append(("alpn", settings["alpn"]))
    query = urllib.parse.urlencode(params)
    fragment = urllib.parse.quote(name or "", safe="")
    return f"vless://{urllib.parse.quote(cid, safe='')}@{host}:{port}?{query}#{fragment}"

def _xray_client_config(
    server: dict[str, Any],
    state: dict[str, Any],
    cid: str,
    name: str,
    cf: dict[str, Any] | None = None,
    service_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not state.get("ok"):
        raise AppError(state.get("error") or "Xray container not found")
    if isinstance(cf, dict) and cf.get("enabled"):
        return _cloudflare_xray_client_config(server, cf, state, cid, name)
    dns = str(server.get("client_dns") or "1.1.1.1, 8.8.8.8")
    dns_parts = [x.strip() for x in dns.split(",") if x.strip()]
    dns1 = dns_parts[0] if dns_parts else "1.1.1.1"
    dns2 = dns_parts[1] if len(dns_parts) > 1 else ""
    endpoint_host = str(server.get("xray_client_endpoint_host") or server.get("ssh_host") or "")
    endpoint_port = int(server.get("xray_client_endpoint_port") or state.get("port") or 443)
    settings = _xray_client_settings(state, service_cfg)
    client_json = _xray_client_json(server, state, cid, service_cfg)
    native = json.dumps(client_json, indent=2)
    compact = json.dumps(client_json, separators=(",", ":"))
    xhttp_defaults = _xray_xhttp_defaults()
    xhttp_defaults.update({
        "xhttp_mode": settings["xhttp_mode"],
        "xhttp_host": settings["xhttp_host"],
        "xhttp_path": settings["xhttp_path"],
        "xhttp_uplink_method": settings["xhttp_uplink_method"],
        "xhttp_disable_grpc": settings["xhttp_disable_grpc"],
        "xhttp_disable_sse": settings["xhttp_disable_sse"],
    })
    xray_container = {
        "last_config": compact,
        "port": str(endpoint_port),
        "site": settings["sni"],
        "transport_proto": "tcp",
        "xhttp": xhttp_defaults,
        "mkcp": {
            "mkcp_tti": settings["mkcp_tti"],
            "mkcp_mtu": settings["mkcp_mtu"],
            "mkcp_uplink_capacity": settings["mkcp_uplink_capacity"],
            "mkcp_downlink_capacity": settings["mkcp_downlink_capacity"],
            "mkcp_cwnd_multiplier": settings["mkcp_cwnd_multiplier"],
            "mkcp_max_sending_window": settings["mkcp_max_sending_window"],
        },
        "xray_alpn": settings["alpn"],
        "xray_fingerprint": settings["fingerprint"],
        "xray_flow": settings["flow"],
        "xray_security": settings["security"],
        "xray_settings_version": 2,
        "xray_sni": settings["sni"],
        "xray_transport": settings["transport"],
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
    vless_url = _xray_vless_url(state, name, cid, endpoint_host, endpoint_port, service_cfg)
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
        "sni": settings["sni"],
        "flow": settings["flow"],
        "fingerprint": settings["fingerprint"],
        "security": settings["security"],
        "network": str(state.get("network") or "tcp"),
        "transport": settings["transport"],
        "alpn": settings["alpn"],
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
        raise AppError("Xray server config is invalid")
    ib = _xray_inbound(cfg)
    if not isinstance(ib, dict):
        raise AppError("Xray inbound not found")
    settings = ib.setdefault("settings", {})
    clients = settings.get("clients")
    if not isinstance(clients, list):
        clients = []
        settings["clients"] = clients
    target = next((c for c in clients if isinstance(c, dict) and str(c.get("id")) == cid), None)
    if target is None:
        raise AppError("User not found", 404)
    return cfg, target, clients

def _create_xray_user(db_path: str, server_id: int, name: str) -> dict[str, Any]:
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise AppError("Valid user name required")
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
        config = _xray_client_config(server, state, cid, name, cf, get_xray_config(db_path, server_id))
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
        raise AppError(state.get("error") or "Xray container not found")
    if not state.get("ok"):
        raise AppError(state.get("error") or "Xray server config is invalid")
    user = next((u for u in state.get("users", []) if u["clientId"] == client_id), None)
    if user is None:
        raise AppError("User not found", 404)
    cf = _cloudflare_sync_if_enabled(db_path, server)
    return {
        "user": user,
        "config": _xray_client_config(
            server, state, client_id, user.get("name") or "", cf, get_xray_config(db_path, server_id)
        ),
    }

def _rename_xray_user(db_path: str, server_id: int, client_id: str, name: str) -> dict[str, Any]:
    name = (name or "").strip()
    if not name or len(name) > 80 or "\n" in name:
        raise AppError("Valid user name required")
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
        config = _xray_client_config(server, state, new_id, name, cf, get_xray_config(db_path, server_id))
        return {
            "user": {
                "clientId": new_id, "name": name, "allowed_ip": "", "allowed_ips": "",
                "creationDate": creation, "flow": str(state.get("flow") or ""),
                "has_config": True, "protocol": "xray",
            },
            "config": config,
        }
