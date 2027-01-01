"""Global service config preset tests."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.domain.errors import AppError
from backend.infrastructure import config_presets, core, orm, services
from backend.tests.conftest import create_server


def test_default_presets_seeded_for_every_service(tower_db: str) -> None:
    presets = config_presets.list_presets(tower_db)
    services_seen = {p["service"] for p in presets if p["is_default"]}
    assert services_seen == set(config_presets.PRESET_SERVICES)
    for service in config_presets.PRESET_SERVICES:
        defaults = [p for p in presets if p["service"] == service and p["is_default"]]
        assert len(defaults) == 1
    awg = next(p for p in presets if p["service"] == "awg" and p["is_default"])
    assert awg["config"]["RandomTrailers"] == "off"
    assert awg["config"]["DisableCookies"] == "off"
    assert "HeaderProtectionKey" not in awg["config"]


def test_preset_crud_default_and_delete_fallback(tower_db: str) -> None:
    sid = create_server(tower_db)
    created = config_presets.create_preset(tower_db, {
        "service": "xray",
        "name": "High port",
        "description": "Custom Xray config",
        "config": {"port": 8443, "sni": "example.com"},
    })
    assert created["config"]["port"] == 8443
    assert created["description"] == "Custom Xray config"

    with pytest.raises(AppError, match="already exists"):
        config_presets.create_preset(tower_db, {"service": "xray", "name": "High port", "config": {}})

    updated = config_presets.update_preset(tower_db, created["id"], {"description": "Updated", "config": {"port": 9443}})
    assert updated["description"] == "Updated"
    assert updated["config"]["port"] == 9443

    config_presets.set_server_service_mode(tower_db, sid, "xray", "preset", created["id"])
    assert config_presets.service_meta(tower_db, sid, "xray")["preset_name"] == "High port"
    assert services.get_server_service_config(tower_db, sid, "xray")["port"] == 9443

    config_presets.delete_preset(tower_db, created["id"])
    meta = config_presets.service_meta(tower_db, sid, "xray")
    assert meta["config_mode"] == "default"
    assert meta["preset_id"] is None

    default = config_presets.get_default_preset(tower_db, "xray")
    with pytest.raises(AppError, match="Cannot delete the default"):
        config_presets.delete_preset(tower_db, default["id"])


def test_mark_default_switches_single_default(tower_db: str) -> None:
    created = config_presets.create_preset(tower_db, {
        "service": "awg",
        "name": "Mobile",
        "config": {"port": 40000, "subnet": "10.9.0.0/24"},
    })
    before = config_presets.get_default_preset(tower_db, "awg")
    marked = config_presets.set_default_preset(tower_db, created["id"])
    assert marked["is_default"] is True
    old = config_presets.get_preset(tower_db, before["id"])
    assert old["is_default"] is False
    default = config_presets.get_default_preset(tower_db, "awg")
    assert default["id"] == created["id"]
    assert default["config"]["port"] == 40000


def test_service_config_modes_and_secret_preservation(tower_db: str) -> None:
    sid = create_server(tower_db)
    preset = config_presets.create_preset(tower_db, {
        "service": "telegram_web",
        "name": "Web edge",
        "config": {"hostname": "proxy.example.com", "acme_email": "ops@example.com"},
    })
    core._service_save_config(tower_db, sid, "telegram_web", {
        "hostname": "proxy.example.com", "acme_email": "ops@example.com",
        "carrier_mode": "https", "http_port": 80, "https_port": 443,
        "workers": "1", "secret": "a" * 32,
    }, config_mode="custom")
    services.update_server_service(tower_db, sid, "telegram_web", {
        "config_mode": "preset", "preset_id": preset["id"],
    })
    cfg = services.get_server_service_config(tower_db, sid, "telegram_web")
    assert cfg["hostname"] == "proxy.example.com"
    assert cfg["secret"] == "a" * 32
    meta = config_presets.service_meta(tower_db, sid, "telegram_web")
    assert meta["config_mode"] == "preset"
    assert meta["preset_name"] == "Web edge"

    # Custom edits switch the server service back to custom mode.
    custom = services.update_server_service(tower_db, sid, "telegram_web", {
        "hostname": "custom.example.com", "acme_email": "ops@example.com",
        "carrier_mode": "websocket", "http_port": 8080, "https_port": 8443, "workers": "2",
    })
    assert custom["hostname"] == "custom.example.com"
    meta = config_presets.service_meta(tower_db, sid, "telegram_web")
    assert meta["config_mode"] == "custom"
    assert meta["preset_id"] is None


def test_api_update_default_and_save_preset_from_service(client: TestClient, tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    monkeypatch.setattr(services, "_probe_containers", lambda server: {"docker": True, "docker_version": "29", "containers": {}})
    response = client.patch(f"/api/servers/{sid}/services/xray", json={
        "config_mode": "custom",
        "port": 18443,
        "transport": "raw",
        "security": "tls",
        "flow": "xtls-rprx-vision",
        "sni": "edge.example.com",
        "fingerprint": "chrome",
        "alpn": "h2",
        "release": "v26.10.31",
    })
    assert response.status_code == 200, response.text
    assert response.json()["config"]["port"] == 18443
    assert response.json()["config_mode"] == "custom"

    saved = client.post(f"/api/servers/{sid}/services/xray/config/save-preset", json={
        "name": "Edge TLS",
        "description": "TLS on 18443",
        "config": {"port": 18443, "sni": "edge.example.com", "security": "tls", "transport": "raw"},
    })
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["preset"]["name"] == "Edge TLS"
    assert data["meta"]["config_mode"] == "preset"
    assert data["preset"]["id"] == data["meta"]["preset_id"]

    updated = client.post(f"/api/servers/{sid}/services/xray/config/default", json={
        "config": {"port": 20443, "sni": "default.example.com", "security": "reality", "transport": "raw", "flow": "xtls-rprx-vision"},
    })
    assert updated.status_code == 200, updated.text
    data = updated.json()
    assert data["meta"]["config_mode"] == "default"
    assert data["config"]["port"] == 20443
    assert data["preset"]["is_default"] is True

    # Global default is shared by all servers.
    sid2 = create_server(tower_db, "Second Server")
    assert services.get_server_service_config(tower_db, sid2, "xray")["port"] == 20443

    listed = client.get("/api/config-presets?service=xray")
    assert listed.status_code == 200
    names = [p["name"] for p in listed.json()["presets"]]
    assert "Edge TLS" in names
    assert any(p["is_default"] for p in listed.json()["presets"])


def test_invalid_preset_config_rejected(tower_db: str) -> None:
    with pytest.raises(AppError):
        config_presets.create_preset(tower_db, {
            "service": "xray",
            "name": "Bad",
            "config": {"port": 70000},
        })
    with pytest.raises(AppError, match="AWG subnet"):
        config_presets.create_preset(tower_db, {
            "service": "awg",
            "name": "Bad subnet",
            "config": {"subnet": "not-a-subnet"},
        })
