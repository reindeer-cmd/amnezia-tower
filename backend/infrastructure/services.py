"""Per-server service management: Amnezia DNS, Telegram MTProxy/Web proxy,
Cloudflare origin and fresh-server provisioning.

All operations use the shared SSH transport helpers from core and per-server
JSON configs in SQLite through the SQLModel ORM.
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import time
from typing import Any

from . import core as _core
from . import bootstrap as _bootstrap
from . import cloudflare as _cloudflare_mod
from . import awg as _awg_mod
from . import xray as _xray_mod
from . import enforcement as _enforcement_mod
from . import config_presets as _preset_mod

for _mod in (_core,):
    for _k, _v in vars(_mod).items():
        if not _k.startswith("__"):
            globals()[_k] = _v


SERVICE_ORDER = ["awg", "xray", "cloudflare", "dns", "telegram_mt", "telegram_web"]
DNS_CONTAINER = "amnezia-dns"
CF_ORIGIN_CONTAINER = "amnezia-xray-cf"
MT_CONTAINER = "amnezia-mtproxy"
WEB_CONTAINER = "amnezia-tproxy"
MT_DEFAULT_PORT = 8443
MT_DEFAULT_DOMAIN = "googletagmanager.com"
WEB_CARRIER_MODES = ["https", "https-lanes", "websocket", "websocket-lanes"]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _ensure_docker_script() -> str:
    return _bootstrap.ensure_docker_script()


def _ensure_docker(server: dict[str, Any]) -> None:
    _bootstrap.ensure_docker(server)


def _run_remote(server: dict[str, Any], script: str, timeout: int = 120) -> str:
    return _run_ssh(server, _header().format(container=_sh_quote("amnezia-service")) + script, timeout=timeout)


def _write_remote_files(server: dict[str, Any], files: dict[str, str], modes: dict[str, str] | None = None,
                        timeout: int = 40) -> None:
    parts = ["set -e"]
    for path, content in files.items():
        raw = content.encode("utf-8") if isinstance(content, str) else content
        b64 = base64.b64encode(raw).decode("ascii")
        parent = path.rsplit("/", 1)[0]
        parts.append(f"$SUDO mkdir -p {_sh_quote(parent)}")
        parts.append(f"printf '%s' '{b64}' | base64 -d | $SUDO tee {_sh_quote(path)} >/dev/null")
        mode = (modes or {}).get(path)
        if mode:
            parts.append(f"$SUDO chmod {mode} {_sh_quote(path)}")
    _run_remote(server, "\n".join(parts), timeout=timeout)


def _probe_containers(server: dict[str, Any]) -> dict[str, Any]:
    script = r'''
printf '\n::DOCKER::\n'; if command -v docker >/dev/null 2>&1; then $SUDO docker version --format '{{.Server.Version}}' 2>&1 || true; else echo MISSING; fi
printf '\n::PS::\n'; if command -v docker >/dev/null 2>&1; then $SUDO docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.Ports}}' 2>&1 || true; fi
printf '\n::END::\n'
'''
    out = _run_remote(server, script, timeout=25)
    sections = _parse_marked_sections(out)
    docker_raw = sections.get("DOCKER", "").strip()
    docker_ok = bool(docker_raw) and docker_raw != "MISSING" and "not found" not in docker_raw.lower()
    containers: dict[str, dict[str, Any]] = {}
    for line in sections.get("PS", "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            containers[parts[0]] = {
                "name": parts[0], "status": parts[1],
                "ports": parts[2] if len(parts) > 2 else "",
            }
    return {"docker": docker_ok, "docker_version": docker_raw, "containers": containers}


def _container_state(info: dict[str, Any], name: str) -> dict[str, Any]:
    c = (info.get("containers") or {}).get(name)
    if not c:
        return {"container": name, "exists": False, "running": False, "health": "missing",
                "status": "not installed", "ports": ""}
    st = str(c.get("status") or "")
    running = st.startswith("Up") or "running" in st.lower()
    health = "healthy" if "(healthy)" in st else ("unhealthy" if "(unhealthy)" in st else ("running" if running else "stopped"))
    return {"container": name, "exists": True, "running": running, "health": health,
            "status": st, "ports": str(c.get("ports") or "")}


def _docker_action(server: dict[str, Any], container: str, action: str) -> str:
    if not CONTAINER_RE.match(container):
        raise AppError("Invalid container name")
    if action not in ("start", "stop", "restart"):
        raise AppError("Invalid container action")
    script = f'''
if ! $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx {_sh_quote(container)}; then
  echo "Container {container} is not installed" >&2
  exit 1
fi
$SUDO docker {action} {_sh_quote(container)} >/dev/null
$SUDO docker ps --filter name={_sh_quote(container)} --format '{{{{.Names}}}} {{{{.Status}}}}' | head -1
'''
    return _run_remote(server, script, timeout=25).strip()


def _ssh_cmd(server: dict[str, Any], script: str, timeout: int = 30) -> str:
    return _run_remote(server, script, timeout=timeout)


# ---------------------------------------------------------------------------
# config models / links
# ---------------------------------------------------------------------------


def _telegram_mt_config(db_path: str, server_id: int, server: dict[str, Any]) -> dict[str, Any]:
    defaults = {
        "port": MT_DEFAULT_PORT,
        "transport_mode": "standard",
        "tls_domain": MT_DEFAULT_DOMAIN,
        "public_host": str(server.get("ssh_host") or ""),
        "tag": "",
        "workers_mode": "auto",
        "workers": "2",
        "secret": "",
    }
    cfg = _service_get_config(db_path, server_id, "telegram_mt", defaults)
    if not re.fullmatch(r"[0-9a-fA-F]{32}", str(cfg.get("secret") or "")):
        cfg["secret"] = secrets.token_hex(16)
        _preset_mod.save_local_fields(db_path, server_id, "telegram_mt", {"secret": cfg["secret"]})
    return cfg


def _telegram_mt_links(server: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    host = str(cfg.get("public_host") or server.get("ssh_host") or "")
    port = int(cfg.get("port") or MT_DEFAULT_PORT)
    secret = str(cfg.get("secret") or "")
    if not host or not secret:
        return {"host": host, "port": port, "secret": secret, "link_secret": "",
                "tg_link": "", "tme_link": ""}
    if str(cfg.get("transport_mode") or "standard") == "faketls":
        domain = str(cfg.get("tls_domain") or MT_DEFAULT_DOMAIN)
        link_secret = "ee" + secret + domain.encode("utf-8").hex()
    else:
        link_secret = "dd" + secret
    return {
        "host": host, "port": port, "secret": secret, "link_secret": link_secret,
        "tg_link": f"tg://proxy?server={host}&port={port}&secret={link_secret}",
        "tme_link": f"https://t.me/proxy?server={host}&port={port}&secret={link_secret}",
    }


def _telegram_web_config(db_path: str, server_id: int) -> dict[str, Any]:
    defaults = {
        "hostname": "", "acme_email": "", "carrier_mode": "https",
        "http_port": 80, "https_port": 443, "workers": "1", "secret": "",
    }
    cfg = _service_get_config(db_path, server_id, "telegram_web", defaults)
    if not re.fullmatch(r"[0-9a-fA-F]{32}", str(cfg.get("secret") or "")):
        cfg["secret"] = secrets.token_hex(16)
        _preset_mod.save_local_fields(db_path, server_id, "telegram_web", {"secret": cfg["secret"]})
    return cfg


def _telegram_web_links(cfg: dict[str, Any]) -> dict[str, Any]:
    host = str(cfg.get("hostname") or "")
    secret = str(cfg.get("secret") or "")
    if not host or not secret:
        return {"host": host, "secret": secret, "tg_link": "", "tme_link": ""}
    return {
        "host": host, "secret": secret,
        "tg_link": f"tg://webproxy?server={host}&secret={secret}",
        "tme_link": f"https://t.me/webproxy?server={host}&secret={secret}",
    }


def get_server_service_config(db_path: str, server_id: int, service: str) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    if service == "awg":
        return _service_get_config(db_path, server_id, "awg", _awg_mod.preset_config_defaults())
    if service == "cloudflare":
        return _cloudflare_mod.get_cloudflare(db_path, server_id)
    if service == "dns":
        cfg = _service_get_config(db_path, server_id, "dns", {"container": DNS_CONTAINER})
        cfg.setdefault("container", DNS_CONTAINER)
        return cfg
    if service == "xray":
        return _xray_mod.get_xray_config(db_path, server_id)
    if service == "telegram_mt":
        cfg = _telegram_mt_config(db_path, server_id, server)
        return {**cfg, "links": _telegram_mt_links(server, cfg)}
    if service == "telegram_web":
        cfg = _telegram_web_config(db_path, server_id)
        return {**cfg, "links": _telegram_web_links(cfg)}
    raise AppError("Unknown service")


def _require_server(db_path: str, server_id: int) -> dict[str, Any]:
    from .servers import get_server
    return get_server(db_path, server_id)


def _snapshot_custom_config(db_path: str, server_id: int, service: str) -> None:
    if service == "cloudflare":
        cfg = {k: v for k, v in _cloudflare_mod._cloudflare_internal(db_path, server_id).items() if k != "server_id"}
        cfg["enabled"] = 1 if cfg.get("enabled") else 0
        _service_save_config(db_path, server_id, "cloudflare", cfg, config_mode="custom")
    elif service == "xray":
        cfg = _xray_mod.get_xray_config(db_path, server_id)
        _service_save_config(db_path, server_id, "xray", cfg, config_mode="custom")
    elif service == "telegram_mt":
        server = _require_server(db_path, server_id)
        cfg = _telegram_mt_config(db_path, server_id, server)
        _service_save_config(db_path, server_id, "telegram_mt", cfg, config_mode="custom")
    elif service == "telegram_web":
        cfg = _telegram_web_config(db_path, server_id)
        _service_save_config(db_path, server_id, "telegram_web", cfg, config_mode="custom")
    elif service == "dns":
        cfg = _service_get_config(db_path, server_id, "dns", {"container": DNS_CONTAINER})
        _service_save_config(db_path, server_id, "dns", cfg, config_mode="custom")
    elif service == "awg":
        cfg = _service_get_config(db_path, server_id, "awg", _awg_mod.preset_config_defaults())
        _service_save_config(db_path, server_id, "awg", cfg, config_mode="custom")


def update_server_service(db_path: str, server_id: int, service: str, data: dict[str, Any]) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    if service not in _preset_mod.PRESET_SERVICES:
        raise AppError("Unknown service")
    data = dict(data or {})
    mode = data.pop("config_mode", None)
    preset_id = data.pop("preset_id", None)
    if mode in ("default", "preset"):
        _preset_mod.set_server_service_mode(
            db_path, server_id, service, mode, int(preset_id) if mode == "preset" and preset_id not in (None, "") else None
        )
        local_updates: dict[str, Any] = {}
        if service == "cloudflare":
            if data.get("clear_token"):
                local_updates["api_token"] = ""
            elif data.get("api_token"):
                local_updates["api_token"] = str(data["api_token"]).strip()
                local_updates["updated_at"] = int(time.time())
        elif service in ("telegram_mt", "telegram_web"):
            if data.get("regenerate_secret"):
                local_updates["secret"] = secrets.token_hex(16)
            elif data.get("secret"):
                local_updates["secret"] = str(data["secret"]).strip()
        if local_updates:
            _preset_mod.save_local_fields(db_path, server_id, service, local_updates)
        return get_server_service_config(db_path, server_id, service)
    if mode == "custom" and not data:
        _snapshot_custom_config(db_path, server_id, service)
        return get_server_service_config(db_path, server_id, service)
    if mode is None and not data:
        return get_server_service_config(db_path, server_id, service)
    if service == "awg":
        existing = _service_get_config(db_path, server_id, "awg", _awg_mod.preset_config_defaults())
        merged = {**existing, **{k: v for k, v in data.items() if k not in ("config_mode", "preset_id")}}
        normalized = _preset_mod.normalize_preset_config("awg", merged)
        _service_save_config(db_path, server_id, "awg", normalized, config_mode="custom")
        return get_server_service_config(db_path, server_id, "awg")
    if service == "cloudflare":
        cfg = _cloudflare_mod.update_cloudflare(db_path, data, server_id)
        _preset_mod.set_server_service_mode(db_path, server_id, service, "custom")
        return cfg
    if service == "dns":
        cfg = _service_get_config(db_path, server_id, "dns", {"container": DNS_CONTAINER})
        container_name = str(data.get("container") or cfg.get("container") or DNS_CONTAINER).strip()
        if not CONTAINER_RE.match(container_name):
            raise AppError("Invalid DNS container name")
        cfg["container"] = container_name
        _service_save_config(db_path, server_id, "dns", cfg, config_mode="custom")
        return get_server_service_config(db_path, server_id, "dns")
    if service == "xray":
        cfg = _xray_mod.update_xray_config(db_path, server_id, data)
        _preset_mod.set_server_service_mode(db_path, server_id, service, "custom")
        return cfg
    if service == "telegram_mt":
        cfg = _telegram_mt_config(db_path, server_id, server)
        if "port" in data and data["port"] not in (None, ""):
            cfg["port"] = int(data["port"])
        if "transport_mode" in data and data["transport_mode"]:
            cfg["transport_mode"] = str(data["transport_mode"]).strip().lower()
        if "tls_domain" in data and data["tls_domain"] is not None:
            cfg["tls_domain"] = str(data["tls_domain"]).strip() or MT_DEFAULT_DOMAIN
        if "public_host" in data and data["public_host"] is not None:
            cfg["public_host"] = str(data["public_host"]).strip()
        if "tag" in data and data["tag"] is not None:
            cfg["tag"] = str(data["tag"]).strip()
        if "workers_mode" in data and data["workers_mode"]:
            cfg["workers_mode"] = str(data["workers_mode"]).strip().lower()
        if "workers" in data and data["workers"] not in (None, ""):
            cfg["workers"] = str(int(data["workers"]))
        if "secret" in data and data["secret"]:
            cfg["secret"] = str(data["secret"]).strip()
        if "regenerate_secret" in data and data["regenerate_secret"]:
            cfg["secret"] = secrets.token_hex(16)
        if not (1 <= int(cfg["port"]) <= 65535):
            raise AppError("MTProxy port must be 1-65535")
        if cfg["transport_mode"] not in ("standard", "faketls"):
            raise AppError("MTProxy transport_mode must be standard or faketls")
        if cfg["workers_mode"] not in ("auto", "manual"):
            raise AppError("MTProxy workers_mode must be auto or manual")
        if not (0 <= int(cfg["workers"]) <= 19):
            raise AppError("MTProxy workers must be 0-19")
        if cfg["tag"] and not re.fullmatch(r"[0-9a-fA-F]{32}", str(cfg["tag"])):
            raise AppError("MTProxy tag must be 32 hex characters or empty")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", str(cfg["secret"])):
            raise AppError("MTProxy secret must be 32 hex characters")
        if cfg["public_host"] and not HOST_RE.match(str(cfg["public_host"])):
            raise AppError("Invalid MTProxy public host")
        if not HOST_RE.match(str(cfg.get("tls_domain") or MT_DEFAULT_DOMAIN)):
            raise AppError("Invalid MTProxy FakeTLS domain")
        _service_save_config(db_path, server_id, "telegram_mt", cfg, config_mode="custom")
        return get_server_service_config(db_path, server_id, "telegram_mt")
    if service == "telegram_web":
        cfg = _telegram_web_config(db_path, server_id)
        for key in ("hostname", "acme_email", "carrier_mode", "workers"):
            if key in data and data[key] is not None:
                cfg[key] = str(data[key]).strip()
        if "http_port" in data and data["http_port"] not in (None, ""):
            cfg["http_port"] = int(data["http_port"])
        if "https_port" in data and data["https_port"] not in (None, ""):
            cfg["https_port"] = int(data["https_port"])
        if "secret" in data and data["secret"]:
            cfg["secret"] = str(data["secret"]).strip()
        if data.get("regenerate_secret"):
            cfg["secret"] = secrets.token_hex(16)
        if cfg.get("hostname") and not HOST_RE.match(str(cfg["hostname"])):
            raise AppError("Invalid Telegram Web proxy hostname")
        if cfg.get("acme_email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", str(cfg["acme_email"])):
            raise AppError("Invalid ACME email")
        if str(cfg.get("carrier_mode") or "https") not in WEB_CARRIER_MODES:
            raise AppError("Invalid carrier mode")
        if not (1 <= int(cfg.get("http_port") or 80) <= 65535) or not (1 <= int(cfg.get("https_port") or 443) <= 65535):
            raise AppError("Invalid Telegram Web proxy ports")
        if not (1 <= int(cfg.get("workers") or 1) <= 32):
            raise AppError("Telegram Web proxy workers must be 1-32")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", str(cfg.get("secret") or "")):
            raise AppError("Telegram Web secret must be 32 hex characters")
        _service_save_config(db_path, server_id, "telegram_web", cfg, config_mode="custom")
        return get_server_service_config(db_path, server_id, "telegram_web")
    raise AppError("Unknown service")


def update_cloudflare_for_server(db_path: str, server_id: int, data: dict[str, Any]) -> dict[str, Any]:
    return _cloudflare_mod.update_cloudflare(db_path, data, server_id)


def cloudflare_deploy_for_server(db_path: str, server_id: int) -> dict[str, Any]:
    return _cloudflare_mod.cloudflare_deploy(db_path, server_id)


def cloudflare_test_for_server(db_path: str, server_id: int) -> dict[str, Any]:
    return _cloudflare_mod.cloudflare_test(db_path, server_id)


def get_server_services(db_path: str, server_id: int) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    info = _probe_containers(server)
    containers = info["containers"]
    cf_internal = _cloudflare_mod._cloudflare_internal(db_path, server_id)
    cf_public = _cloudflare_mod._cloudflare_public(cf_internal)
    awg_cfg = get_server_service_config(db_path, server_id, "awg")
    mt_cfg = _telegram_mt_config(db_path, server_id, server)
    web_cfg = _telegram_web_config(db_path, server_id)
    xray_cfg = _xray_mod.get_xray_config(db_path, server_id)
    dns_cfg = _service_get_config(db_path, server_id, "dns", {"container": DNS_CONTAINER})
    dns_cfg = {"container": dns_cfg.get("container") or DNS_CONTAINER, "network": "amnezia-dns-net", "ip": "172.29.172.254"}

    def svc_status(name: str) -> dict[str, Any]:
        st = _container_state({"containers": containers}, name)
        st["name"] = name
        return st

    def mode_meta(name: str) -> dict[str, Any]:
        return _preset_mod.service_meta(db_path, server_id, name)

    services: dict[str, Any] = {
        "order": SERVICE_ORDER,
        "awg": {
            "id": "awg", "label": "AmneziaWG", "description": "UDP VPN (AmneziaWG 3.1) — container " + server["container"],
            **svc_status(server["container"]), "managed_by": "awg",
            "config": awg_cfg, **mode_meta("awg"),
        },
        "xray": {
            "id": "xray",
            "label": "Xray core",
            "description": (
                f"VLESS · {xray_cfg['transport']}/{xray_cfg['security']} · port {xray_cfg['port']} "
                f"— container {server['xray_container']}"
            ),
            **svc_status(server["xray_container"]),
            "managed_by": "xray",
            "config": xray_cfg, **mode_meta("xray"),
        },
        "cloudflare": {
            "id": "cloudflare", "label": "Cloudflare agent", "description": "Cloudflare Worker WebSocket front + local origin",
            **svc_status(CF_ORIGIN_CONTAINER), "managed_by": "cloudflare",
            "config": cf_public, "enabled": bool(cf_public.get("enabled")),
            "worker_host": cf_public.get("worker_host") or "", **mode_meta("cloudflare"),
        },
        "dns": {
            "id": "dns", "label": "Amnezia DNS", "description": "Unbound DNS resolver for VPN containers (172.29.172.254)",
            **svc_status(DNS_CONTAINER), "managed_by": "service",
            "config": dns_cfg, **mode_meta("dns"),
        },
        "telegram_mt": {
            "id": "telegram_mt", "label": "Telegram MTProxy", "description": "MTProto proxy (Standard or FakeTLS)",
            **svc_status(MT_CONTAINER), "managed_by": "service",
            "config": mt_cfg, "links": _telegram_mt_links(server, mt_cfg), **mode_meta("telegram_mt"),
        },
        "telegram_web": {
            "id": "telegram_web", "label": "Telegram Web proxy", "description": "TProxy + Caddy (Telegram Web proxy; needs domain/ACME)",
            **svc_status(WEB_CONTAINER), "managed_by": "service",
            "config": web_cfg, "links": _telegram_web_links(web_cfg), **mode_meta("telegram_web"),
        },
    }
    return {"server_id": server_id, "docker": info["docker"], "docker_version": info["docker_version"],
            "containers": containers, "services": services, "order": SERVICE_ORDER}


# ---------------------------------------------------------------------------
# installers
# ---------------------------------------------------------------------------


def install_dns(db_path: str, server_id: int, force: bool = False) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    container = DNS_CONTAINER
    with _lock_for(server_id):
        info = _probe_containers(server)
        if container in info["containers"] and not force:
            if not _container_state(info, container)["running"]:
                _docker_action(server, container, "start")
            return get_server_services(db_path, server_id)
        _ensure_docker(server)
        # Dockerfile (base image mvance/unbound) with Amnezia forward config
        dns_cfg = '''domain-insecure: "coin."
domain-insecure: "emc."
domain-insecure: "lib."
domain-insecure: "bazar."
domain-insecure: "enum."
stub-zone:
   name: coin.
   stub-host: seed1.emercoin.com
   stub-host: seed2.emercoin.com
   stub-first: yes
stub-zone:
   name: emc.
   stub-host: seed1.emercoin.com
   stub-host: seed2.emercoin.com
   stub-first: yes
stub-zone:
   name: lib.
   stub-host: seed1.emercoin.com
   stub-host: seed2.emercoin.com
   stub-first: yes
stub-zone:
   name: bazar.
   stub-host: seed1.emercoin.com
   stub-host: seed2.emercoin.com
   stub-first: yes
stub-zone:
   name: enum.
   stub-host: seed1.emercoin.com
   stub-host: seed2.emercoin.com
   stub-first: yes
forward-zone:
   name: "."
   forward-tls-upstream: yes
   forward-addr: 1.1.1.1@853
   forward-addr: 1.0.0.1@853
'''
        b64 = base64.b64encode(dns_cfg.encode()).decode()
        script = f'''
set -e
$SUDO mkdir -p /opt/amnezia/amnezia-dns
printf '%s' '{b64}' | base64 -d | $SUDO tee /opt/amnezia/amnezia-dns/forward-records.conf >/dev/null
$SUDO tee /opt/amnezia/amnezia-dns/Dockerfile >/dev/null <<'DOCKERFILE'
FROM mvance/unbound:latest
RUN echo {b64} | base64 -d > /opt/unbound/etc/unbound/forward-records.conf
DOCKERFILE
if ! $SUDO docker image inspect amnezia-dns:latest >/dev/null 2>&1 || [ "{1 if force else 0}" = "1" ]; then
  $SUDO docker build --pull -t amnezia-dns:latest /opt/amnezia/amnezia-dns >/tmp/amnezia-dns-build.log 2>&1 || {{ cat /tmp/amnezia-dns-build.log >&2; exit 3; }}
fi
if ! $SUDO docker network inspect amnezia-dns-net >/dev/null 2>&1; then
  $SUDO docker network create --subnet=172.29.172.0/24 amnezia-dns-net >/dev/null
fi
if $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx {_sh_quote(container)}; then
  $SUDO docker rm -f {_sh_quote(container)} >/dev/null
fi
$SUDO docker run -d --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 --restart always --network amnezia-dns-net \
  --ip=172.29.172.254 --name {_sh_quote(container)} amnezia-dns:latest >/dev/null
sleep 0.5
$SUDO docker ps --filter name={_sh_quote(container)} --format '{{{{.Names}}}} {{{{.Status}}}}'
'''
        _run_remote(server, script, timeout=180)
        return get_server_services(db_path, server_id)


def install_xray_core(
    db_path: str,
    server_id: int,
    force: bool = False,
    rebuild_image: bool = False,
) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    xname = str(server.get("xray_container") or "amnezia-xray")
    xname_q = _sh_quote(xname)
    cfg = _xray_mod.get_xray_config(db_path, server_id)
    with _lock_for(server_id):
        probe = _xray_mod._probe_xray_from_server(server)
        if probe.get("ok") and not force:
            return probe
        _ensure_docker(server)
        release = str(cfg["release"])
        security = str(cfg["security"])
        port = int(cfg["port"])
        rebuild_flag = "1" if rebuild_image else "0"
        prepare_script = f'''
set -e
ARCH=$(uname -m)
case "$ARCH" in
  x86_64) XZIP="Xray-linux-64.zip" ;;
  aarch64|arm64) XZIP="Xray-linux-arm64-v8a.zip" ;;
  *) XZIP="Xray-linux-64.zip" ;;
esac
NEED_BUILD=0
CURRENT_RELEASE=$($SUDO cat /opt/amnezia/xray-build/release.txt 2>/dev/null || true)
if [ "{rebuild_flag}" = "1" ]; then
  NEED_BUILD=1
elif ! $SUDO docker image inspect amnezia-xray:latest >/dev/null 2>&1; then
  NEED_BUILD=1
elif ! $SUDO docker run --rm --entrypoint xray amnezia-xray:latest version >/dev/null 2>&1; then
  NEED_BUILD=1
elif [ "$CURRENT_RELEASE" != "{release}" ]; then
  NEED_BUILD=1
fi
if [ "$NEED_BUILD" = "1" ]; then
  $SUDO mkdir -p /opt/amnezia/xray-build
  $SUDO tee /opt/amnezia/xray-build/Dockerfile >/dev/null <<'DOCKERFILE'
FROM alpine:3.15
ARG XZIP=Xray-linux-64.zip
RUN apk add --no-cache ca-certificates curl unzip bash openssl && \\
    mkdir -p /opt/amnezia/xray && \\
    curl -fL --retry 3 --max-time 180 "https://github.com/XTLS/Xray-core/releases/download/{release}/${{XZIP}}" -o /tmp/xray.zip && \\
    unzip -o /tmp/xray.zip -d /usr/local/bin && chmod +x /usr/local/bin/xray && rm -f /tmp/xray.zip
DOCKERFILE
  $SUDO docker build --pull --build-arg XZIP="$XZIP" -t amnezia-xray:latest /opt/amnezia/xray-build >/tmp/amnezia-xray-build.log 2>&1 || {{ cat /tmp/amnezia-xray-build.log >&2; exit 3; }}
  printf '%s\\n' "{release}" | $SUDO tee /opt/amnezia/xray-build/release.txt >/dev/null
fi
$SUDO mkdir -p /opt/amnezia/xray
has_key() {{ [ -f "$1" ] && [ -n "$(tr -d '[:space:]' < "$1" 2>/dev/null)" ]; }}
parse_priv() {{
  printf '%s\\n' "$1" | sed -n 's/.*[Pp]rivate[ ]*[Kk]ey:[[:space:]]*//p' | head -1 | tr -d '[:space:]'
}}
parse_pub() {{
  PUB=$(printf '%s\\n' "$1" | sed -n 's/.*(PublicKey):[[:space:]]*//p' | head -1)
  [ -z "$PUB" ] && PUB=$(printf '%s\\n' "$1" | sed -n 's/.*[Pp]ublic[ ]*[Kk]ey:[[:space:]]*//p' | head -1)
  printf '%s' "$PUB" | tr -d '[:space:]'
}}
if ! has_key /opt/amnezia/xray/xray_uuid.key; then
  UUID=$($SUDO docker run --rm --entrypoint xray amnezia-xray:latest uuid 2>/dev/null | head -1 || true)
  [ -z "$UUID" ] && UUID=$(cat /proc/sys/kernel/random/uuid 2>/dev/null || true)
  [ -z "$UUID" ] && UUID=$(python3 -c 'import uuid; print(uuid.uuid4())' 2>/dev/null || true)
  [ -n "$UUID" ] && printf '%s\\n' "$UUID" > /opt/amnezia/xray/xray_uuid.key
fi
if ! has_key /opt/amnezia/xray/xray_short_id.key; then
  SID=$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \\n')
  [ -n "$SID" ] && printf '%s\\n' "$SID" > /opt/amnezia/xray/xray_short_id.key
fi
if has_key /opt/amnezia/xray/xray_private.key && ! has_key /opt/amnezia/xray/xray_public.key; then
  PRIV=$(tr -d '[:space:]' < /opt/amnezia/xray/xray_private.key)
  K=$($SUDO docker run --rm --entrypoint xray amnezia-xray:latest x25519 -i "$PRIV" 2>/dev/null || true)
  PUB=$(parse_pub "$K")
  [ -n "$PUB" ] && printf '%s\\n' "$PUB" > /opt/amnezia/xray/xray_public.key
fi
if ! has_key /opt/amnezia/xray/xray_private.key || ! has_key /opt/amnezia/xray/xray_public.key; then
  K=$($SUDO docker run --rm --entrypoint xray amnezia-xray:latest x25519 2>/dev/null || true)
  PRIV=$(parse_priv "$K")
  PUB=$(parse_pub "$K")
  if [ -n "$PRIV" ] && [ -n "$PUB" ]; then
    printf '%s\\n' "$PRIV" > /opt/amnezia/xray/xray_private.key.tmp
    printf '%s\\n' "$PUB" > /opt/amnezia/xray/xray_public.key.tmp
    mv /opt/amnezia/xray/xray_private.key.tmp /opt/amnezia/xray/xray_private.key
    mv /opt/amnezia/xray/xray_public.key.tmp /opt/amnezia/xray/xray_public.key
  else
    echo "xray x25519 failed: $K" >&2
    exit 4
  fi
fi
if [ "{security}" = "tls" ]; then
  if ! has_key /opt/amnezia/xray/tls_cert.pem || ! has_key /opt/amnezia/xray/tls_key.pem; then
    $SUDO docker run --rm --entrypoint sh -v /opt/amnezia/xray:/keys amnezia-xray:latest -c 'openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=amnezia-xray" -keyout /keys/tls_key.pem -out /keys/tls_cert.pem >/dev/null 2>&1'
  fi
  FP=$($SUDO docker run --rm --entrypoint sh -v /opt/amnezia/xray:/keys amnezia-xray:latest -c 'openssl x509 -noout -fingerprint -sha256 -in /keys/tls_cert.pem | sed "s/.*=//" | tr -d ":\\n" | tr "A-F" "a-f"')
  printf '%s\\n' "$FP" > /opt/amnezia/xray/tls_fingerprint
fi
printf '\\n::UUID::\\n'; cat /opt/amnezia/xray/xray_uuid.key 2>/dev/null || true
printf '\\n::PRIV::\\n'; cat /opt/amnezia/xray/xray_private.key 2>/dev/null || true
printf '\\n::PUB::\\n'; cat /opt/amnezia/xray/xray_public.key 2>/dev/null || true
printf '\\n::SID::\\n'; cat /opt/amnezia/xray/xray_short_id.key 2>/dev/null || true
printf '\\n::TLSFP::\\n'; cat /opt/amnezia/xray/tls_fingerprint 2>/dev/null || true
printf '\\n::EXISTING::\\n'; cat /opt/amnezia/xray/server.json 2>/dev/null || true
printf '\\n::TABLE::\\n'; cat /opt/amnezia/xray/clientsTable 2>/dev/null || true
printf '\\n::END::\\n'
'''
        prepare_out = _run_remote(server, prepare_script, timeout=300)
        sections = _parse_marked_sections(prepare_out)
        keys = {
            "uuid": sections.get("UUID", "").strip(),
            "private_key": sections.get("PRIV", "").strip(),
            "public_key": sections.get("PUB", "").strip(),
            "short_id": sections.get("SID", "").strip(),
            "tls_fingerprint": sections.get("TLSFP", "").strip(),
        }
        for key in ("uuid", "private_key", "public_key", "short_id"):
            if not keys[key]:
                raise AppError(f"Xray key setup failed: missing {key}")
        existing_cfg: dict[str, Any] | None = None
        raw_existing = sections.get("EXISTING", "").strip()
        if raw_existing:
            try:
                parsed = json.loads(raw_existing)
                if isinstance(parsed, dict):
                    existing_cfg = parsed
            except Exception:
                existing_cfg = None
        table = _xray_mod._parse_xray_clients_table(sections.get("TABLE", ""))
        if not table:
            created = time.strftime("%a %b %d %H:%M:%S %Y")
            table = [{"clientId": keys["uuid"], "name": "admin", "creationDate": created}]
        server_config = _xray_mod.build_xray_server_config(cfg, keys, existing_cfg)
        cfg_b64 = base64.b64encode(json.dumps(server_config, indent=4).encode("utf-8")).decode("ascii")
        table_b64 = base64.b64encode(
            _xray_mod._serialize_xray_clients_table(table).encode("utf-8")
        ).decode("ascii")
        run_script = f'''
set -e
$SUDO mkdir -p /opt/amnezia/xray
printf '%s' '{cfg_b64}' | base64 -d | $SUDO tee /opt/amnezia/xray/server.new.json >/dev/null
$SUDO docker run --rm --entrypoint xray -v /opt/amnezia/xray:/opt/amnezia/xray amnezia-xray:latest -test -format json -config /opt/amnezia/xray/server.new.json >/tmp/amnezia-xray-test.log 2>&1 || {{ cat /tmp/amnezia-xray-test.log >&2; $SUDO rm -f /opt/amnezia/xray/server.new.json; echo "Xray rejected server config" >&2; exit 5; }}
if [ ! -s /opt/amnezia/xray/clientsTable ]; then
  printf '%s' '{table_b64}' | base64 -d | $SUDO tee /opt/amnezia/xray/clientsTable >/dev/null
fi
$SUDO mv -f /opt/amnezia/xray/server.new.json /opt/amnezia/xray/server.json
if $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx {xname_q}; then
  $SUDO docker rm -f {xname_q} >/dev/null
fi
$SUDO docker run -d --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 --restart always --name {xname_q} \\
  --entrypoint xray -p {port}:{port}/tcp -p {port}:{port}/udp \\
  -v /opt/amnezia/xray:/opt/amnezia/xray amnezia-xray:latest \\
  run -c /opt/amnezia/xray/server.json >/dev/null
if $SUDO docker network inspect amnezia-dns-net >/dev/null 2>&1; then
  $SUDO docker network connect amnezia-dns-net {xname_q} >/dev/null 2>&1 || true
fi
for i in 1 2 3 4 5 6 7 8 9 10; do
  ST=$($SUDO docker ps --filter name={xname_q} --format '{{{{.Status}}}}' | head -1)
  case "$ST" in Up*) echo "$ST"; exit 0;; esac
  sleep 0.5
done
$SUDO docker logs --tail 80 {xname_q} >&2 || true
echo "Xray container failed to start" >&2
exit 6
'''
        _run_remote(server, run_script, timeout=120)
        result = _xray_mod._probe_xray_from_server(server)
        if not result.get("ok"):
            raise AppError(
                "Xray installed but probe failed: "
                + str(result.get("error") or result.get("status") or "unknown error")
            )
        return result


MT_START_SCRIPT = r'''#!/bin/sh
set -u
PORT="${MTPROXY_PORT:-8443}"
SECRET="$(cat /data/secret 2>/dev/null || true)"
if [ -z "$SECRET" ]; then echo "mtproxy secret missing"; exit 1; fi
if [ ! -s /data/proxy-secret ]; then
  curl -fsSL --max-time 20 https://core.telegram.org/getProxySecret -o /data/proxy-secret || true
fi
if [ ! -s /data/proxy-multi.conf ]; then
  curl -fsSL --max-time 20 https://core.telegram.org/getProxyConfig -o /data/proxy-multi.conf || true
fi
EXTERNAL_IP=""
for url in https://api.ipify.org https://ifconfig.me https://icanhazip.com; do
  EXTERNAL_IP=$(curl -s --max-time 5 "$url" 2>/dev/null || true)
  [ -n "$EXTERNAL_IP" ] && break
done
INTERNAL_IP=$(hostname -i 2>/dev/null | awk '{print $1}')
NAT_ARG=""
if [ -n "$INTERNAL_IP" ] && [ -n "$EXTERNAL_IP" ] && [ "$INTERNAL_IP" != "$EXTERNAL_IP" ]; then
  NAT_ARG="--nat-info ${INTERNAL_IP}:${EXTERNAL_IP}"
fi
TAG_ARG=""
[ -n "${MTPROXY_TAG:-}" ] && TAG_ARG="-P ${MTPROXY_TAG}"
DOMAIN_ARG=""
if [ "${MTPROXY_TRANSPORT_MODE:-standard}" = "faketls" ] && [ -n "${MTPROXY_TLS_DOMAIN:-}" ]; then
  DOMAIN_ARG="--domain ${MTPROXY_TLS_DOMAIN}"
fi
WORKERS="${MTPROXY_WORKERS:-2}"
exec mtproto-proxy -u root -p 2398 -H "$PORT" -S "$SECRET" --aes-pwd /data/proxy-secret \
  -M "$WORKERS" -C 60000 --allow-skip-dh $NAT_ARG $TAG_ARG $DOMAIN_ARG /data/proxy-multi.conf
'''


def install_telegram_mt(db_path: str, server_id: int, force: bool = False) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    with _lock_for(server_id):
        cfg = _telegram_mt_config(db_path, server_id, server)
        _ensure_docker(server)
        port = int(cfg.get("port") or MT_DEFAULT_PORT)
        mode = str(cfg.get("transport_mode") or "standard")
        domain = str(cfg.get("tls_domain") or MT_DEFAULT_DOMAIN)
        tag = str(cfg.get("tag") or "")
        workers_mode = str(cfg.get("workers_mode") or "auto")
        workers = str(cfg.get("workers") or ("0" if mode == "faketls" else "2")) if workers_mode == "auto" else str(cfg.get("workers") or "2")
        if workers_mode == "auto":
            workers = "0" if mode == "faketls" else "2"
        public_host = str(cfg.get("public_host") or server.get("ssh_host") or "")
        secret = str(cfg.get("secret") or "")
        _write_remote_files(server, {
            "/opt/amnezia/mtproxy/start.sh": MT_START_SCRIPT,
            "/opt/amnezia/mtproxy/data/secret": secret + "\n",
        }, modes={"/opt/amnezia/mtproxy/start.sh": "755"})
        script = f'''
set -e
if ! $SUDO docker image inspect amneziavpn/mtproxy:latest >/dev/null 2>&1; then
  $SUDO docker pull amneziavpn/mtproxy:latest >/tmp/amnezia-mtproxy-pull.log 2>&1 || {{ cat /tmp/amnezia-mtproxy-pull.log >&2; exit 3; }}
fi
if $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx {_sh_quote(MT_CONTAINER)}; then
  $SUDO docker rm -f {_sh_quote(MT_CONTAINER)} >/dev/null
fi
$SUDO docker run -d --name {_sh_quote(MT_CONTAINER)} --restart always \
  --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 \\
  -p {port}:{port}/tcp \\
  -e MTPROXY_PORT={port} \\
  -e MTPROXY_TRANSPORT_MODE={_sh_quote(mode)} \\
  -e MTPROXY_TLS_DOMAIN={_sh_quote(domain)} \\
  -e MTPROXY_WORKERS={_sh_quote(workers)} \\
  -e MTPROXY_TAG={_sh_quote(tag)} \\
  -e MTPROXY_PUBLIC_HOST={_sh_quote(public_host)} \\
  -v /opt/amnezia/mtproxy/data:/data \\
  -v /opt/amnezia/mtproxy/start.sh:/opt/amnezia/start.sh:ro \\
  amneziavpn/mtproxy:latest >/dev/null
sleep 0.6
$SUDO docker ps --filter name={_sh_quote(MT_CONTAINER)} --format '{{{{.Names}}}} {{{{.Status}}}}'
'''
        _run_remote(server, script, timeout=180)
        return get_server_services(db_path, server_id)


TPROXY_START_SCRIPT = r'''#!/bin/sh
set -u
SECRET="$(cat /data/secret 2>/dev/null || true)"
if [ -z "$SECRET" ]; then echo "tproxy secret missing"; exit 1; fi
mkdir -p /data/caddy /data/site
export XDG_DATA_HOME=/data/caddy
export XDG_CONFIG_HOME=/data/caddy
if [ ! -s /data/proxy-secret ]; then curl -fsSL --max-time 20 https://core.telegram.org/getProxySecret -o /data/proxy-secret || true; fi
if [ ! -s /data/proxy-multi.conf ]; then curl -fsSL --max-time 20 https://core.telegram.org/getProxyConfig -o /data/proxy-multi.conf || true; fi
WORKERS="${TPROXY_WORKERS:-1}"
INTERNAL_IP=$(hostname -i 2>/dev/null | awk '{print $1}')
EXTERNAL_IP="${SERVER_IP_ADDRESS:-}"
if [ -z "$EXTERNAL_IP" ]; then EXTERNAL_IP=$(curl -s --max-time 5 https://api.ipify.org 2>/dev/null || true); fi
NAT_ARG=""
if [ -n "$INTERNAL_IP" ] && [ -n "$EXTERNAL_IP" ] && [ "$INTERNAL_IP" != "$EXTERNAL_IP" ]; then
  NAT_ARG="--nat-info ${INTERNAL_IP}:${EXTERNAL_IP}"
fi
mtproto-proxy -u root -p 8888 -H 2398 -S "$SECRET" --aes-pwd /data/proxy-secret \
  -M "$WORKERS" -C 60000 --allow-skip-dh $NAT_ARG /data/proxy-multi.conf &
MPID=$!
tproxy-server -config /data/config.json &
RPID=$!
caddy run --config /data/Caddyfile --adapter caddyfile &
CPID=$!
trap 'kill $MPID $RPID $CPID 2>/dev/null; wait' TERM INT
wait $MPID $RPID $CPID
'''


def install_telegram_web(db_path: str, server_id: int, force: bool = False) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    with _lock_for(server_id):
        cfg = _telegram_web_config(db_path, server_id)
        host = str(cfg.get("hostname") or "").strip()
        email = str(cfg.get("acme_email") or "").strip()
        if not host or not email:
            raise AppError("Telegram Web proxy needs a hostname and ACME email (domain pointing to the server; ports 80/443 reachable)")
        http_port = int(cfg.get("http_port") or 80)
        https_port = int(cfg.get("https_port") or 443)
        conflict = _host_port_conflict(server, [http_port, https_port], WEB_CONTAINER)
        if conflict:
            raise AppError(conflict, 409)
        _ensure_docker(server)
        secret = str(cfg.get("secret") or "")
        carrier = str(cfg.get("carrier_mode") or "https")
        workers = str(cfg.get("workers") or "1")
        site_id = __import__("hashlib").sha256((host + secret).encode()).hexdigest()[:12]
        index_html = f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{host}</title></head>
<body><h1>{host}</h1><p>This host is reserved. Ref {site_id}.</p></body></html>
'''
        config_json = json.dumps({
            "public_hostname": host,
            "listen": "127.0.0.1:8080",
            "admin_listen": "127.0.0.1:8081",
            "public_dir": "/data/site",
            "profiles_file": "/data/profiles.json",
            "enable_pprof": False,
        }, indent=2)
        profiles_json = json.dumps({
            "profiles": [{"name": "default", "secret": secret, "backend": "127.0.0.1:2398", "carrier_mode": carrier}]
        }, indent=2)
        caddyfile = f'''{{
    email {email}
    admin off
    servers {{
        protocols h1 h2
        timeouts {{
            read_header 10s
            read_body 60s
        }}
    }}
}}
{host} {{
    reverse_proxy 127.0.0.1:8080 {{
        transport http {{
            read_timeout 40s
            write_timeout 40s
        }}
        header_up X-Forwarded-For {{remote_host}}
        header_up X-Forwarded-Proto {{scheme}}
        header_up X-Forwarded-Host {{host}}
    }}
}}
'''
        meta = f"hostname={host}\nemail={email}\ncarrier={carrier}\nworkers={workers}\nhttp_port={http_port}\nhttps_port={https_port}\n"
        _write_remote_files(server, {
            "/opt/amnezia/tproxy/start.sh": TPROXY_START_SCRIPT,
            "/opt/amnezia/tproxy/data/secret": secret + "\n",
            "/opt/amnezia/tproxy/data/config.json": config_json,
            "/opt/amnezia/tproxy/data/profiles.json": profiles_json,
            "/opt/amnezia/tproxy/data/Caddyfile": caddyfile,
            "/opt/amnezia/tproxy/data/site/index.html": index_html,
            "/opt/amnezia/tproxy/data/tproxy-meta": meta,
        }, modes={"/opt/amnezia/tproxy/start.sh": "755"})
        script = f'''
set -e
if ! $SUDO docker image inspect amneziavpn/tproxy:latest >/dev/null 2>&1; then
  $SUDO docker pull amneziavpn/tproxy:latest >/tmp/amnezia-tproxy-pull.log 2>&1 || {{ cat /tmp/amnezia-tproxy-pull.log >&2; exit 3; }}
fi
if $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx {_sh_quote(WEB_CONTAINER)}; then
  $SUDO docker rm -f {_sh_quote(WEB_CONTAINER)} >/dev/null
fi
$SUDO docker run -d --name {_sh_quote(WEB_CONTAINER)} --restart always \
  --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 \\
  -p {http_port}:80/tcp -p {https_port}:443/tcp \\
  -e TPROXY_WORKERS={_sh_quote(workers)} -e SERVER_IP_ADDRESS={_sh_quote(str(server.get('ssh_host') or ''))} \\
  -v /opt/amnezia/tproxy/data:/data \\
  -v /opt/amnezia/tproxy/start.sh:/opt/amnezia/start.sh:ro \\
  amneziavpn/tproxy:latest >/dev/null
sleep 0.6
$SUDO docker ps --filter name={_sh_quote(WEB_CONTAINER)} --format '{{{{.Names}}}} {{{{.Status}}}}'
'''
        _run_remote(server, script, timeout=180)
        return get_server_services(db_path, server_id)


def _host_port_conflict(server: dict[str, Any], ports: list[int], ignore_container: str) -> str | None:
    info = _probe_containers(server)
    for container_name, container in (info.get("containers") or {}).items():
        if container_name == ignore_container:
            continue
        port_text = str(container.get("ports") or "")
        for port in ports:
            if f":{port}->" in port_text:
                return f"Host port {port} is already used by container '{container_name}'. Change the proxy port or move the conflicting service."
    return None


def service_logs(db_path: str, server_id: int, service: str) -> dict[str, Any]:
    """Fetch recent container logs quickly without persisting them or probing all services."""
    server = _require_server(db_path, server_id)
    containers = {
        "awg": str(server.get("container") or "amnezia-awg2"),
        "xray": str(server.get("xray_container") or "amnezia-xray"),
        "cloudflare": CF_ORIGIN_CONTAINER,
        "dns": DNS_CONTAINER,
        "telegram_mt": MT_CONTAINER,
        "telegram_web": WEB_CONTAINER,
    }
    if service not in containers:
        raise AppError("Unknown service", 400)
    container = containers[service]
    script = f"$SUDO docker logs --tail 100 {_sh_quote(container)} 2>&1 || true"
    logs = _run_remote(server, script, timeout=20)
    if "configured logging driver does not support reading" in logs:
        logs = (
            "Container logs are disabled for this container (it was created with Docker's "
            "--log-driver=none).\nReinstall / reconfigure this service from the Services tab "
            "to enable log capture, or check the service status/config above."
        )
    return {"ok": True, "service": service, "container": container, "logs": logs}


def update_default_config_from_service(db_path: str, server_id: int, service: str,
                                       data: dict[str, Any]) -> dict[str, Any]:
    _require_server(db_path, server_id)
    if service not in _preset_mod.PRESET_SERVICES:
        raise AppError("Unknown service")
    result = _preset_mod.update_default_from_service(db_path, server_id, service, data or {})
    return {
        "ok": True,
        "service": service,
        "preset": result["preset"],
        "meta": result["meta"],
        "config": get_server_service_config(db_path, server_id, service),
    }


def save_preset_from_service(db_path: str, server_id: int, service: str,
                             name: str, description: str, data: dict[str, Any]) -> dict[str, Any]:
    _require_server(db_path, server_id)
    if service not in _preset_mod.PRESET_SERVICES:
        raise AppError("Unknown service")
    result = _preset_mod.save_preset_from_service(
        db_path, server_id, service, name, description, data or {}
    )
    return {
        "ok": True,
        "service": service,
        "preset": result["preset"],
        "meta": result["meta"],
        "config": get_server_service_config(db_path, server_id, service),
    }


# ---------------------------------------------------------------------------
# actions + provisioning
# ---------------------------------------------------------------------------


def service_action(db_path: str, server_id: int, service: str, action: str) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    action = (action or "").strip().lower()
    if service not in SERVICE_ORDER:
        raise AppError("Unknown service")
    if action in ("install", "configure", "apply", "reinstall"):
        force = action in ("reinstall",)
        if service == "awg":
            detail = _awg_mod.probe_server(db_path, server_id)
            cfg = get_server_service_config(db_path, server_id, "awg")
            if detail.get("container_exists"):
                if action == "install":
                    return {"ok": True, "service": service, "message": "already installed", "services": get_server_services(db_path, server_id)}
                _awg_mod.apply_server_config(db_path, server_id, cfg)
            else:
                _awg_mod.install_server(db_path, server_id)
        elif service == "xray":
            _xray_mod._probe_xray_from_server(server)
            if action == "reinstall":
                install_xray_core(db_path, server_id, force=True, rebuild_image=True)
            elif action in ("configure", "apply"):
                install_xray_core(db_path, server_id, force=True, rebuild_image=False)
            else:
                install_xray_core(db_path, server_id, force=False, rebuild_image=False)
        elif service == "dns":
            install_dns(db_path, server_id, force=force)
        elif service == "telegram_mt":
            install_telegram_mt(db_path, server_id, force=True)
        elif service == "telegram_web":
            install_telegram_web(db_path, server_id, force=True)
        elif service == "cloudflare":
            _cloudflare_mod._cloudflare_sync_origin_from_server(server, _cloudflare_mod._cloudflare_internal(db_path, server_id))
        return {"ok": True, "service": service, "action": action, "services": get_server_services(db_path, server_id)}
    if service == "cloudflare":
        if action == "deploy":
            res = _cloudflare_mod.cloudflare_deploy(db_path, server_id)
            res["services"] = get_server_services(db_path, server_id)
            return res
        if action == "test":
            res = _cloudflare_mod.cloudflare_test(db_path, server_id)
            res["services"] = get_server_services(db_path, server_id)
            return res
        if action in ("start", "stop", "restart"):
            _docker_action(server, CF_ORIGIN_CONTAINER, action)
            return {"ok": True, "service": service, "action": action, "services": get_server_services(db_path, server_id)}
        if action == "logs":
            return service_logs(db_path, server_id, service)
        raise AppError("Unsupported Cloudflare action")
    container = {
        "awg": str(server.get("container") or "amnezia-awg2"),
        "xray": str(server.get("xray_container") or "amnezia-xray"),
        "dns": DNS_CONTAINER,
        "telegram_mt": MT_CONTAINER,
        "telegram_web": WEB_CONTAINER,
    }.get(service)
    if not container:
        raise AppError("Unknown service")
    if action in ("start", "stop", "restart"):
        out = _docker_action(server, container, action)
        return {"ok": True, "service": service, "action": action, "container": container,
                "status": out, "services": get_server_services(db_path, server_id)}
    if action == "logs":
        return service_logs(db_path, server_id, service)
    raise AppError("Unsupported action: " + action)


def provision_server(db_path: str, server_id: int, services: list[str] | None = None,
                     deploy_cloudflare: bool = False, progress=None) -> dict[str, Any]:
    server = _require_server(db_path, server_id)
    requested = services or ["awg", "xray", "dns", "telegram_mt", "cloudflare"]
    requested = [s for s in SERVICE_ORDER if s in requested]
    results: dict[str, Any] = {}
    total = max(1, len(requested))
    done = 0
    if progress:
        try:
            progress(3, "Preparing server packages and Docker…")
        except Exception:
            pass
    bootstrap_error = None
    try:
        _bootstrap.ensure_docker(server)
        results["bootstrap"] = {"ok": True, "message": "Server packages and Docker ready"}
    except Exception as exc:  # noqa: BLE001
        bootstrap_error = str(exc)
        results["bootstrap"] = {"ok": False, "error": bootstrap_error}
    for svc in SERVICE_ORDER:
        if svc not in requested:
            results[svc] = {"ok": False, "skipped": True, "message": "not selected"}
            continue
        if bootstrap_error:
            results[svc] = {
                "ok": False,
                "error": "Server preparation failed: " + bootstrap_error,
            }
            continue
        if progress:
            try:
                progress(5 + int(85 * done / total), f"Provisioning {svc}…")
            except Exception:
                pass
        done += 1
        try:
            if svc == "awg":
                detail = _awg_mod.probe_server(db_path, server_id)
                if not detail.get("container_exists"):
                    _awg_mod.install_server(db_path, server_id)
                    results[svc] = {"ok": True, "message": "AmneziaWG installed"}
                else:
                    results[svc] = {"ok": True, "message": "AmneziaWG already installed"}
            elif svc == "xray":
                state = _xray_mod._probe_xray_from_server(server)
                if not state.get("ok"):
                    install_xray_core(db_path, server_id)
                    results[svc] = {"ok": True, "message": "Xray core installed"}
                else:
                    results[svc] = {"ok": True, "message": "Xray core already installed"}
            elif svc == "dns":
                info = _probe_containers(server)
                if DNS_CONTAINER not in info["containers"]:
                    install_dns(db_path, server_id)
                    results[svc] = {"ok": True, "message": "Amnezia DNS installed"}
                else:
                    results[svc] = {"ok": True, "message": "Amnezia DNS already installed"}
            elif svc == "telegram_mt":
                info = _probe_containers(server)
                if MT_CONTAINER not in info["containers"]:
                    install_telegram_mt(db_path, server_id)
                    results[svc] = {"ok": True, "message": "Telegram MTProxy installed"}
                else:
                    results[svc] = {"ok": True, "message": "Telegram MTProxy already installed"}
            elif svc == "telegram_web":
                cfg = _telegram_web_config(db_path, server_id)
                if not cfg.get("hostname") or not cfg.get("acme_email"):
                    results[svc] = {"ok": False, "skipped": True, "message": "needs hostname + ACME email"}
                else:
                    install_telegram_web(db_path, server_id)
                    results[svc] = {"ok": True, "message": "Telegram Web proxy installed"}
            elif svc == "cloudflare":
                if not _xray_mod._probe_xray_from_server(server).get("ok"):
                    results[svc] = {"ok": False, "error": "Xray core must be installed before Cloudflare origin"}
                    continue
                cf = _cloudflare_mod._cloudflare_internal(db_path, server_id)
                _cloudflare_mod._cloudflare_sync_origin_from_server(server, cf)
                if deploy_cloudflare:
                    if not cf.get("worker_name") or not cf.get("api_token"):
                        results[svc] = {"ok": False, "error": "Cloudflare Worker name and API token are required to deploy"}
                        continue
                    res = _cloudflare_mod.cloudflare_deploy(db_path, server_id)
                    results[svc] = {"ok": True, "message": "origin synced + Worker deployed", "worker_host": res.get("worker_host")}
                else:
                    results[svc] = {"ok": True, "message": "Cloudflare origin synced"}
        except Exception as exc:  # noqa: BLE001
            results[svc] = {"ok": False, "error": str(exc)}
    if progress:
        try:
            progress(94, "Installing offline user-policy enforcer…")
        except Exception:
            pass
    if bootstrap_error:
        results["enforcement"] = {"ok": False, "error": "Skipped: server preparation failed"}
    else:
        try:
            _enforcement_mod.push_server_policy(db_path, server_id)
            results["enforcement"] = {"ok": True, "message": "offline user policy enforcer installed and synced"}
        except Exception as exc:  # noqa: BLE001
            results["enforcement"] = {"ok": False, "error": str(exc)}
    if progress:
        try:
            progress(96, "Refreshing service state…")
        except Exception:
            pass
    ok = all((r.get("ok") or r.get("skipped")) for r in results.values())
    return {"ok": ok, "server_id": server_id, "results": results,
            "services": get_server_services(db_path, server_id)}
