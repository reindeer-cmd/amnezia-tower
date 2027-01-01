"""Global service configuration presets and per-server config mode resolution."""
from __future__ import annotations

import json
import re
import time
from typing import Any

from sqlmodel import select

from . import core as _core
from . import orm

PRESET_SERVICES = ["awg", "xray", "cloudflare", "dns", "telegram_mt", "telegram_web"]
SERVICE_LABELS = {
    "awg": "AmneziaWG",
    "xray": "Xray core",
    "cloudflare": "Cloudflare agent",
    "dns": "Amnezia DNS",
    "telegram_mt": "Telegram MTProxy",
    "telegram_web": "Telegram Web proxy",
}
CONFIG_MODES = ("default", "preset", "custom")

# Fields that stay local to a server and are never stored in global presets.
LOCAL_FIELDS: dict[str, set[str]] = {
    "awg": set(),
    "xray": set(),
    "cloudflare": {"api_token", "updated_at"},
    "dns": set(),
    "telegram_mt": {"secret"},
    "telegram_web": {"secret"},
}

_AWG_STRING_FIELDS = [
    "I1", "I2", "I3", "I4", "I5", "ContentPaddingAddition",
    "RekeyAfterTime", "RekeyTimeout", "RejectAfterTime", "KeepaliveTimeout",
    "MaxHandshakeAttempts", "RandomTrailers", "DisableCookies",
]
_AWG_INT_FIELDS = ["Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4"]
_AWG_HEADER_FIELDS = ["H1", "H2", "H3", "H4"]
_SUBNET_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})/(\d{1,2})$")


def default_preset_name(service: str) -> str:
    return "Default"


def preset_defaults(service: str) -> dict[str, Any]:
    """Return the default preset field set for a service."""
    if service == "awg":
        from . import awg as awg_mod
        return awg_mod.preset_config_defaults()
    if service == "xray":
        from . import xray as xray_mod
        return xray_mod.xray_config_defaults()
    if service == "cloudflare":
        return {
            "enabled": False,
            "account_id": "",
            "worker_name": "",
            "worker_host": "",
            "worker_edge_ip": "",
            "ws_path": "",
            "origin_host": "",
            "origin_port": 8080,
        }
    if service == "dns":
        return {"container": "amnezia-dns"}
    if service == "telegram_mt":
        return {
            "port": 8443,
            "transport_mode": "standard",
            "tls_domain": "googletagmanager.com",
            "public_host": "",
            "tag": "",
            "workers_mode": "auto",
            "workers": "2",
        }
    if service == "telegram_web":
        return {
            "hostname": "",
            "acme_email": "",
            "carrier_mode": "https",
            "http_port": 80,
            "https_port": 443,
            "workers": "1",
        }
    raise _core.AppError("Unknown service")


def _int_value(value: Any, default: int, lo: int, hi: int, label: str) -> int:
    if value in (None, ""):
        value = default
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise _core.AppError(f"{label} must be an integer") from exc
    if not (lo <= number <= hi):
        raise _core.AppError(f"{label} must be between {lo} and {hi}")
    return number


def _normalize_awg(cfg: dict[str, Any]) -> dict[str, Any]:
    out = preset_defaults("awg")
    out.update({k: cfg[k] for k in out if k in cfg and cfg[k] is not None})
    out["port"] = _int_value(out.get("port"), 0, 0, 65535, "AWG port")
    subnet = str(out.get("subnet") or "10.8.1.0/24").strip()
    match = _SUBNET_RE.match(subnet)
    if not match or any(int(p) > 255 for p in match.group(1).split(".")) or int(match.group(2)) > 32:
        raise _core.AppError("AWG subnet must be an IPv4 CIDR such as 10.8.1.0/24")
    out["subnet"] = subnet
    for key in _AWG_INT_FIELDS:
        out[key] = str(_int_value(out.get(key), 0, 0, 65535, f"AWG {key}"))
    for key in _AWG_HEADER_FIELDS:
        value = str(out.get(key) if out.get(key) is not None else "").strip() or "0"
        if not re.fullmatch(r"\d+(?:-\d+)?", value):
            raise _core.AppError(f"AWG {key} must be an integer or range")
        out[key] = value
    for key in _AWG_STRING_FIELDS:
        value = str(out.get(key) if out.get(key) is not None else "").strip()
        if key in ("RandomTrailers", "DisableCookies"):
            low = value.lower() or "off"
            if low not in ("on", "off"):
                raise _core.AppError(f"AWG {key} must be on or off")
            value = low
        out[key] = value
    return out


def _normalize_telegram_mt(cfg: dict[str, Any]) -> dict[str, Any]:
    out = preset_defaults("telegram_mt")
    out.update({k: cfg[k] for k in out if k in cfg and cfg[k] is not None})
    out["port"] = _int_value(out.get("port"), 8443, 1, 65535, "MTProxy port")
    mode = str(out.get("transport_mode") or "standard").strip().lower()
    if mode not in ("standard", "faketls"):
        raise _core.AppError("MTProxy transport_mode must be standard or faketls")
    out["transport_mode"] = mode
    domain = str(out.get("tls_domain") or "").strip() or "googletagmanager.com"
    if not _core.HOST_RE.match(domain):
        raise _core.AppError("Invalid MTProxy FakeTLS domain")
    out["tls_domain"] = domain
    public_host = str(out.get("public_host") or "").strip()
    if public_host and not _core.HOST_RE.match(public_host):
        raise _core.AppError("Invalid MTProxy public host")
    out["public_host"] = public_host
    tag = str(out.get("tag") or "").strip()
    if tag and not re.fullmatch(r"[0-9a-fA-F]{32}", tag):
        raise _core.AppError("MTProxy tag must be 32 hex characters or empty")
    out["tag"] = tag
    workers_mode = str(out.get("workers_mode") or "auto").strip().lower()
    if workers_mode not in ("auto", "manual"):
        raise _core.AppError("MTProxy workers_mode must be auto or manual")
    out["workers_mode"] = workers_mode
    out["workers"] = str(_int_value(out.get("workers"), 2, 0, 19, "MTProxy workers"))
    return out


def _normalize_telegram_web(cfg: dict[str, Any]) -> dict[str, Any]:
    out = preset_defaults("telegram_web")
    out.update({k: cfg[k] for k in out if k in cfg and cfg[k] is not None})
    for key in ("hostname", "acme_email", "carrier_mode", "workers"):
        out[key] = str(out.get(key) or "").strip()
    if out["hostname"] and not _core.HOST_RE.match(out["hostname"]):
        raise _core.AppError("Invalid Telegram Web proxy hostname")
    if out["acme_email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", out["acme_email"]):
        raise _core.AppError("Invalid ACME email")
    if out["carrier_mode"] not in ("https", "https-lanes", "websocket", "websocket-lanes"):
        raise _core.AppError("Invalid carrier mode")
    out["http_port"] = _int_value(out.get("http_port"), 80, 1, 65535, "Telegram Web HTTP port")
    out["https_port"] = _int_value(out.get("https_port"), 443, 1, 65535, "Telegram Web HTTPS port")
    out["workers"] = str(_int_value(out.get("workers"), 1, 1, 32, "Telegram Web workers"))
    return out


def _normalize_cloudflare(cfg: dict[str, Any]) -> dict[str, Any]:
    out = preset_defaults("cloudflare")
    out.update({k: cfg[k] for k in out if k in cfg and cfg[k] is not None})
    out["enabled"] = bool(out.get("enabled"))
    account_id = str(out.get("account_id") or "").strip()
    if account_id and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
        raise _core.AppError("Invalid Cloudflare account ID")
    out["account_id"] = account_id
    worker_name = str(out.get("worker_name") or "").strip()
    worker_host = _core._clean_host(out.get("worker_host") or "")
    if worker_name and ("://" in worker_name or ".workers.dev" in worker_name):
        wh = _core._clean_host(worker_name)
        if wh.endswith(".workers.dev"):
            if not worker_host:
                worker_host = wh
            worker_name = wh.split(".", 1)[0]
    if worker_name and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", worker_name):
        raise _core.AppError("Invalid Cloudflare Worker name")
    if worker_host and not worker_host.endswith(".workers.dev"):
        raise _core.AppError("Worker hostname must end with .workers.dev")
    if worker_host and not _core.HOST_RE.match(worker_host):
        raise _core.AppError("Invalid Cloudflare Worker hostname")
    edge_ip = _core._clean_host(out.get("worker_edge_ip") or "")
    if edge_ip and not _core.HOST_RE.match(edge_ip):
        raise _core.AppError("Invalid Cloudflare edge IP override")
    origin_host = _core._clean_host(out.get("origin_host") or "")
    if origin_host and not _core.HOST_RE.match(origin_host):
        raise _core.AppError("Invalid Cloudflare origin hostname")
    ws_path = str(out.get("ws_path") or "").strip()
    if ws_path:
        if not ws_path.startswith("/"):
            ws_path = "/" + ws_path
        if re.fullmatch(r"/[A-Za-z0-9._~/-]{1,128}", ws_path) is None:
            raise _core.AppError("Invalid WebSocket path")
    out.update({
        "worker_name": worker_name,
        "worker_host": worker_host,
        "worker_edge_ip": edge_ip,
        "ws_path": ws_path,
        "origin_host": origin_host,
        "origin_port": _int_value(out.get("origin_port"), 8080, 1, 65535, "Cloudflare origin port"),
    })
    return out


def _normalize_dns(cfg: dict[str, Any]) -> dict[str, Any]:
    out = preset_defaults("dns")
    out.update({k: cfg[k] for k in out if k in cfg and cfg[k] is not None})
    container = str(out.get("container") or "amnezia-dns").strip() or "amnezia-dns"
    if not _core.CONTAINER_RE.match(container):
        raise _core.AppError("Invalid DNS container name")
    out["container"] = container
    return out


def normalize_preset_config(service: str, data: dict[str, Any] | None,
                            base: dict[str, Any] | None = None) -> dict[str, Any]:
    if service not in PRESET_SERVICES:
        raise _core.AppError("Unknown service")
    base_cfg = preset_defaults(service)
    if isinstance(base, dict):
        for key in list(base_cfg):
            if key in base and base[key] is not None:
                base_cfg[key] = base[key]
    data = data if isinstance(data, dict) else {}
    for key in list(base_cfg):
        if key in data and data[key] is not None:
            base_cfg[key] = data[key]
    if service == "awg":
        return _normalize_awg(base_cfg)
    if service == "xray":
        from . import xray as xray_mod
        return xray_mod.normalize_xray_config(base_cfg)
    if service == "telegram_mt":
        return _normalize_telegram_mt(base_cfg)
    if service == "telegram_web":
        return _normalize_telegram_web(base_cfg)
    if service == "cloudflare":
        return _normalize_cloudflare(base_cfg)
    return _normalize_dns(base_cfg)


def strip_local_fields(service: str, config: dict[str, Any]) -> dict[str, Any]:
    local = LOCAL_FIELDS.get(service, set())
    return {k: v for k, v in config.items() if k not in local}


def _public_preset(row: Any) -> dict[str, Any]:
    try:
        config = json.loads(row.config_json or "{}")
    except Exception:
        config = {}
    if not isinstance(config, dict):
        config = {}
    return {
        "id": int(row.id),
        "service": row.service,
        "name": row.name,
        "description": row.description or "",
        "config": config,
        "is_default": bool(row.is_default),
        "created_at": int(row.created_at or 0),
        "updated_at": int(row.updated_at or 0),
    }


def ensure_default_presets(db_path: str) -> None:
    """Ensure each service type has at least one default preset."""
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        changed = False
        for service in PRESET_SERVICES:
            rows = session.exec(
                select(orm.ConfigPreset).where(orm.ConfigPreset.service == service)
            ).all()
            if not rows:
                cfg = preset_defaults(service)
                session.add(orm.ConfigPreset(
                    service=service,
                    name=default_preset_name(service),
                    description=f"Built-in default {SERVICE_LABELS.get(service, service)} configuration",
                    config_json=json.dumps(cfg, separators=(",", ":")),
                    is_default=1,
                    created_at=now,
                    updated_at=now,
                ))
                changed = True
                continue
            defaults = [r for r in rows if int(r.is_default or 0) == 1]
            if not defaults:
                rows[0].is_default = 1
                changed = True
            elif len(defaults) > 1:
                keep = min(defaults, key=lambda r: int(r.id or 0))
                for row in defaults:
                    if row is not keep:
                        row.is_default = 0
                changed = True
        if changed:
            session.commit()


def list_presets(db_path: str, service: str | None = None) -> list[dict[str, Any]]:
    ensure_default_presets(db_path)
    with orm.session_scope(db_path) as session:
        stmt = select(orm.ConfigPreset)
        if service:
            if service not in PRESET_SERVICES:
                raise _core.AppError("Unknown service")
            stmt = stmt.where(orm.ConfigPreset.service == service)
        rows = session.exec(stmt).all()
        order = {s: i for i, s in enumerate(PRESET_SERVICES)}
        rows.sort(key=lambda r: (order.get(r.service, 99), 0 if r.is_default else 1, r.name.lower(), int(r.id or 0)))
        return [_public_preset(r) for r in rows]


def get_preset(db_path: str, preset_id: int) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        row = session.get(orm.ConfigPreset, int(preset_id))
        if row is None:
            raise _core.AppError("Config preset not found", 404)
        return _public_preset(row)


def get_default_preset(db_path: str, service: str) -> dict[str, Any]:
    ensure_default_presets(db_path)
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ConfigPreset).where(
                orm.ConfigPreset.service == service,
                orm.ConfigPreset.is_default == 1,
            )
        ).first()
        if row is None:
            raise _core.AppError("Default config preset not found", 500)
        return _public_preset(row)


def _validate_name(name: Any) -> str:
    text = str(name or "").strip()
    if not text or len(text) > 80 or "\n" in text:
        raise _core.AppError("Valid preset name is required")
    return text


def _validate_description(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) > 500:
        raise _core.AppError("Preset description is too long")
    return text


def create_preset(db_path: str, data: dict[str, Any]) -> dict[str, Any]:
    service = str(data.get("service") or "").strip().lower()
    if service not in PRESET_SERVICES:
        raise _core.AppError("Unknown service")
    name = _validate_name(data.get("name"))
    description = _validate_description(data.get("description"))
    config = normalize_preset_config(service, data.get("config") if isinstance(data.get("config"), dict) else {})
    config = strip_local_fields(service, config)
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        dup = session.exec(
            select(orm.ConfigPreset).where(
                orm.ConfigPreset.service == service,
                orm.ConfigPreset.name == name,
            )
        ).first()
        if dup is not None:
            raise _core.AppError("A config preset with this name already exists for this service", 409)
        if data.get("is_default"):
            for row in session.exec(
                select(orm.ConfigPreset).where(orm.ConfigPreset.service == service)
            ).all():
                row.is_default = 0
                session.add(row)
        row = orm.ConfigPreset(
            service=service,
            name=name,
            description=description,
            config_json=json.dumps(config, separators=(",", ":")),
            is_default=1 if data.get("is_default") else 0,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return _public_preset(row)


def update_preset(db_path: str, preset_id: int, data: dict[str, Any]) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        row = session.get(orm.ConfigPreset, int(preset_id))
        if row is None:
            raise _core.AppError("Config preset not found", 404)
        service = row.service
        if "name" in data and data["name"] is not None:
            name = _validate_name(data["name"])
            dup = session.exec(
                select(orm.ConfigPreset).where(
                    orm.ConfigPreset.service == service,
                    orm.ConfigPreset.name == name,
                    orm.ConfigPreset.id != row.id,
                )
            ).first()
            if dup is not None:
                raise _core.AppError("A config preset with this name already exists for this service", 409)
            row.name = name
        if "description" in data and data["description"] is not None:
            row.description = _validate_description(data["description"])
        if "config" in data and data["config"] is not None:
            if not isinstance(data["config"], dict):
                raise _core.AppError("Preset config must be an object")
            try:
                current = json.loads(row.config_json or "{}")
            except Exception:
                current = {}
            config = normalize_preset_config(service, data["config"], base=current if isinstance(current, dict) else None)
            row.config_json = json.dumps(strip_local_fields(service, config), separators=(",", ":"))
        if "is_default" in data and data["is_default"] is not None:
            want = bool(data["is_default"])
            if want:
                for other in session.exec(
                    select(orm.ConfigPreset).where(orm.ConfigPreset.service == service)
                ).all():
                    other.is_default = 1 if other.id == row.id else 0
                    session.add(other)
            elif int(row.is_default or 0) == 1:
                raise _core.AppError("Choose another default preset before clearing the default flag")
        row.updated_at = int(time.time())
        session.add(row)
        session.commit()
        session.refresh(row)
        return _public_preset(row)


def delete_preset(db_path: str, preset_id: int) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        row = session.get(orm.ConfigPreset, int(preset_id))
        if row is None:
            raise _core.AppError("Config preset not found", 404)
        if int(row.is_default or 0) == 1:
            raise _core.AppError("Cannot delete the default preset; choose another default first", 409)
        service = row.service
        for svc_row in session.exec(
            select(orm.ServerService).where(
                orm.ServerService.preset_id == int(preset_id),
            )
        ).all():
            svc_row.config_mode = "default"
            svc_row.preset_id = None
            session.add(svc_row)
        session.delete(row)
        session.commit()
        return {"ok": True, "id": int(preset_id), "service": service}


def set_default_preset(db_path: str, preset_id: int) -> dict[str, Any]:
    with orm.session_scope(db_path) as session:
        row = session.get(orm.ConfigPreset, int(preset_id))
        if row is None:
            raise _core.AppError("Config preset not found", 404)
        now = int(time.time())
        for other in session.exec(
            select(orm.ConfigPreset).where(orm.ConfigPreset.service == row.service)
        ).all():
            other.is_default = 1 if other.id == row.id else 0
            other.updated_at = now
            session.add(other)
        session.commit()
        session.refresh(row)
        return _public_preset(row)


def update_default_preset_config(db_path: str, service: str, data: dict[str, Any]) -> dict[str, Any]:
    ensure_default_presets(db_path)
    default = get_default_preset(db_path, service)
    config = normalize_preset_config(service, data, base=default["config"])
    with orm.session_scope(db_path) as session:
        row = session.get(orm.ConfigPreset, int(default["id"]))
        if row is None:
            raise _core.AppError("Default config preset not found", 500)
        row.config_json = json.dumps(strip_local_fields(service, config), separators=(",", ":"))
        row.updated_at = int(time.time())
        session.add(row)
        session.commit()
        session.refresh(row)
        return _public_preset(row)


def _server_service_row(db_path: str, server_id: int, service: str) -> dict[str, Any] | None:
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ServerService).where(
                orm.ServerService.server_id == int(server_id),
                orm.ServerService.service == service,
            )
        ).first()
        return orm.row_dict(row) if row is not None else None


def _local_config(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    try:
        data = json.loads(row.get("config_json") or "{}")
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def service_meta(db_path: str, server_id: int, service: str) -> dict[str, Any]:
    ensure_default_presets(db_path)
    row = _server_service_row(db_path, server_id, service)
    mode = str((row or {}).get("config_mode") or ("default" if row is None else "custom"))
    if mode not in CONFIG_MODES:
        mode = "custom" if row is not None else "default"
    preset_id = (row or {}).get("preset_id")
    preset_name = ""
    if mode == "preset" and preset_id is not None:
        try:
            preset = get_preset(db_path, int(preset_id))
            if preset["service"] != service:
                mode, preset_id = "default", None
            else:
                preset_name = preset["name"]
        except Exception:
            mode, preset_id = "default", None
    default_name = ""
    try:
        default_name = get_default_preset(db_path, service)["name"]
    except Exception:
        default_name = "Default"
    if mode == "default":
        preset_name = default_name
    return {
        "config_mode": mode,
        "preset_id": int(preset_id) if mode == "preset" and preset_id is not None else None,
        "preset_name": preset_name,
        "default_preset_name": default_name,
    }


def resolve_server_service_config(db_path: str, server_id: int, service: str,
                                  defaults: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve effective config for a server service from its mode/preset/local fields."""
    if service not in PRESET_SERVICES:
        base = dict(defaults or {})
        row = _server_service_row(db_path, server_id, service)
        local = _local_config(row)
        base.update(local)
        return base
    ensure_default_presets(db_path)
    row = _server_service_row(db_path, server_id, service)
    mode = str((row or {}).get("config_mode") or ("default" if row is None else "custom"))
    if mode not in CONFIG_MODES:
        mode = "custom" if row is not None else "default"
    preset: dict[str, Any] | None = None
    if mode == "default":
        try:
            preset = get_default_preset(db_path, service)
        except Exception:
            preset = None
    elif mode == "preset":
        preset_id = (row or {}).get("preset_id")
        if preset_id is not None:
            try:
                candidate = get_preset(db_path, int(preset_id))
                if candidate["service"] == service:
                    preset = candidate
            except Exception:
                preset = None
        if preset is None:
            try:
                preset = get_default_preset(db_path, service)
            except Exception:
                preset = None
    base = dict(defaults or {})
    if mode in ("default", "preset"):
        if isinstance(preset, dict) and isinstance(preset.get("config"), dict):
            base.update(preset["config"])
        local = _local_config(row)
        for key in LOCAL_FIELDS.get(service, set()):
            if key in local:
                base[key] = local[key]
        return base
    local = _local_config(row)
    base.update(local)
    return base


def set_server_service_mode(db_path: str, server_id: int, service: str,
                            mode: str, preset_id: int | None = None) -> dict[str, Any]:
    if mode not in CONFIG_MODES:
        raise _core.AppError("Invalid config mode")
    if mode == "preset":
        if preset_id in (None, ""):
            raise _core.AppError("preset_id is required for preset mode")
        preset = get_preset(db_path, int(preset_id))
        if preset["service"] != service:
            raise _core.AppError("Config preset belongs to a different service")
        preset_id = int(preset_id)
    else:
        preset_id = None
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ServerService).where(
                orm.ServerService.server_id == int(server_id),
                orm.ServerService.service == service,
            )
        ).first()
        if row is None:
            row = orm.ServerService(
                server_id=int(server_id),
                service=service,
                enabled=1,
                config_json="{}",
                config_mode=mode,
                preset_id=preset_id,
                updated_at=now,
            )
            session.add(row)
        else:
            row.config_mode = mode
            row.preset_id = preset_id
            row.updated_at = now
            session.add(row)
        session.commit()
    return service_meta(db_path, int(server_id), service)


def save_local_fields(db_path: str, server_id: int, service: str,
                      updates: dict[str, Any]) -> dict[str, Any]:
    """Update local-only config fields without changing the current config mode."""
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        row = session.exec(
            select(orm.ServerService).where(
                orm.ServerService.server_id == int(server_id),
                orm.ServerService.service == service,
            )
        ).first()
        if row is None:
            row = orm.ServerService(
                server_id=int(server_id), service=service, enabled=1,
                config_json="{}", config_mode="default", preset_id=None,
                updated_at=now,
            )
            session.add(row)
            local: dict[str, Any] = {}
        else:
            try:
                local = json.loads(row.config_json or "{}")
            except Exception:
                local = {}
            if not isinstance(local, dict):
                local = {}
        local.update(updates)
        row.config_json = json.dumps(local, separators=(",", ":"))
        row.updated_at = now
        session.add(row)
        session.commit()
        return _public_config_row(row)


def _public_config_row(row: Any) -> dict[str, Any]:
    try:
        local = json.loads(row.config_json or "{}")
    except Exception:
        local = {}
    return {
        "server_id": int(row.server_id),
        "service": row.service,
        "enabled": bool(row.enabled),
        "config_json": local,
        "config_mode": row.config_mode,
        "preset_id": row.preset_id,
        "updated_at": int(row.updated_at or 0),
    }


def update_default_from_service(db_path: str, server_id: int, service: str,
                                data: dict[str, Any]) -> dict[str, Any]:
    if service not in PRESET_SERVICES:
        raise _core.AppError("Unknown service")
    current = resolve_server_service_config(db_path, server_id, service, preset_defaults(service))
    merged = {k: v for k, v in current.items() if k not in LOCAL_FIELDS.get(service, set())}
    merged.update(data or {})
    preset = update_default_preset_config(db_path, service, merged)
    meta = set_server_service_mode(db_path, server_id, service, "default")
    return {"preset": preset, "meta": meta}


def save_preset_from_service(db_path: str, server_id: int, service: str,
                             name: str, description: str, data: dict[str, Any]) -> dict[str, Any]:
    if service not in PRESET_SERVICES:
        raise _core.AppError("Unknown service")
    current = resolve_server_service_config(db_path, server_id, service, preset_defaults(service))
    merged = {k: v for k, v in current.items() if k not in LOCAL_FIELDS.get(service, set())}
    merged.update(data or {})
    preset = create_preset(db_path, {
        "service": service,
        "name": name,
        "description": description,
        "config": merged,
    })
    meta = set_server_service_mode(db_path, server_id, service, "preset", preset["id"])
    return {"preset": preset, "meta": meta}
