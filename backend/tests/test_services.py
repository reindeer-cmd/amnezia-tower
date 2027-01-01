"""Backend service adapter tests (fast logs, Telegram Web install safeguards)."""
from __future__ import annotations

import pytest

from backend.domain.errors import AppError
from backend.infrastructure import cloudflare, core, services
from backend.tests.conftest import create_server


def test_service_logs_is_fast_docker_logs_only(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    calls: list[tuple[str, int]] = []

    def fake_remote(server, script, timeout=30):
        calls.append((script, timeout))
        return "line one\nline two"

    monkeypatch.setattr(services, "_run_remote", fake_remote)
    result = services.service_logs(tower_db, sid, "awg")
    assert result == {"ok": True, "service": "awg", "container": "amnezia-awg2", "logs": "line one\nline two"}
    assert len(calls) == 1
    assert "docker logs --tail 100" in calls[0][0]
    assert calls[0][1] == 20


def test_service_logs_explains_disabled_logging_driver(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    monkeypatch.setattr(
        services,
        "_run_remote",
        lambda server, script, timeout=30: "Error response from daemon: configured logging driver does not support reading",
    )
    result = services.service_logs(tower_db, sid, "awg")
    assert "logs are disabled" in result["logs"]
    assert "Reinstall" in result["logs"]


def test_telegram_web_install_detects_host_port_conflict(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    core._service_save_config(
        tower_db,
        sid,
        "telegram_web",
        {
            "hostname": "proxy.example.com",
            "acme_email": "ops@example.com",
            "carrier_mode": "https",
            "http_port": 80,
            "https_port": 443,
            "workers": "1",
            "secret": "a" * 32,
        },
    )
    monkeypatch.setattr(
        services,
        "_probe_containers",
        lambda server: {"containers": {"amnezia-xray": {"ports": "0.0.0.0:443->443/tcp, [::]:443->443/tcp"}}},
    )
    monkeypatch.setattr(services, "_write_remote_files", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not write files")))
    with pytest.raises(AppError) as exc_info:
        services.install_telegram_web(tower_db, sid)
    assert exc_info.value.status == 409
    assert "443" in exc_info.value.message
    assert "amnezia-xray" in exc_info.value.message


def test_telegram_web_install_action_runs_installer_once(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    installs: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        services,
        "install_telegram_web",
        lambda db_path, server_id, force=False: installs.append((int(server_id), bool(force))) or {"ok": True},
    )
    monkeypatch.setattr(services, "get_server_services", lambda db_path, server_id: {"server_id": server_id})
    result = services.service_action(tower_db, sid, "telegram_web", "install")
    assert result["ok"] is True
    assert installs == [(sid, True)]


def test_cloudflare_worker_deploy_error_adds_scope_hint(monkeypatch) -> None:
    def deny(*args, **kwargs):
        raise AppError("No access to the specified resource.", 403)

    monkeypatch.setattr(cloudflare, "_cf_request", deny)
    with pytest.raises(AppError) as exc_info:
        cloudflare._cf_deploy_worker("token", "account123", "worker-name", "export default {}")
    assert "Workers Scripts" in exc_info.value.message
    assert "403" == str(exc_info.value.status)
