"""Backend service adapter tests (fast logs, Telegram Web install safeguards)."""
from __future__ import annotations

import pytest

from backend.domain.errors import AppError
from backend.infrastructure import bootstrap, cloudflare, core, services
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


def test_xray_service_config_update_and_validation(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    monkeypatch.setattr(
        services,
        "_probe_containers",
        lambda server: {"docker": True, "docker_version": "29", "containers": {}},
    )
    cfg = services.update_server_service(
        tower_db,
        sid,
        "xray",
        {
            "port": 8443,
            "transport": "xhttp",
            "security": "none",
            "sni": "cdn.example.com",
            "fingerprint": "chrome",
            "xhttp_mode": "packet-up",
            "xhttp_host": "edge.example.com",
            "xhttp_path": "tunnel",
            "xhttp_disable_grpc": False,
        },
    )
    assert cfg["port"] == 8443
    assert cfg["transport"] == "xhttp"
    assert cfg["security"] == "none"
    assert cfg["flow"] == ""
    assert cfg["xhttp_path"] == "/tunnel"
    assert cfg["xhttp_disable_grpc"] is False
    fetched = services.get_server_service_config(tower_db, sid, "xray")
    assert fetched["sni"] == "cdn.example.com"
    all_services = services.get_server_services(tower_db, sid)
    assert all_services["services"]["xray"]["config"]["transport"] == "xhttp"

    with pytest.raises(AppError, match="REALITY is not supported"):
        services.update_server_service(tower_db, sid, "xray", {"transport": "mkcp", "security": "reality"})
    with pytest.raises(AppError, match="Xray port"):
        services.update_server_service(tower_db, sid, "xray", {"port": 70000})


def test_install_xray_core_dockerfile_and_config(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    services.update_server_service(tower_db, sid, "xray", {"port": 8443})
    scripts: list[str] = []
    probes = [
        {"ok": False, "error": "Container 'amnezia-xray' not found"},
        {"ok": True, "status": "ok", "port": 8443, "container_exists": True},
    ]

    def fake_remote(server, script, timeout=30):
        scripts.append(script)
        if len(scripts) == 1:
            return (
                "::UUID::\nuuid-test\n::PRIV::\npriv-test\n::PUB::\npub-test\n"
                "::SID::\nshort-test\n::TLSFP::\n\n::EXISTING::\n\n::TABLE::\n\n::END::\n"
            )
        return "Up 1 second"

    monkeypatch.setattr(services, "_ensure_docker", lambda server: None)
    monkeypatch.setattr(services, "_run_remote", fake_remote)
    monkeypatch.setattr(
        services._xray_mod,
        "_probe_xray_from_server",
        lambda server: probes.pop(0),
    )
    result = services.install_xray_core(tower_db, sid, force=True)
    assert result["ok"] is True
    assert len(scripts) == 2
    prepare, deploy = scripts
    assert "ARG XZIP=Xray-linux-64.zip" in prepare
    assert 'releases/download/v26.10.31/${XZIP}' in prepare
    assert '--build-arg XZIP="$XZIP"' in prepare
    assert 'if [ "reality" = "tls" ]; then' in prepare
    assert "-test -format json -config /opt/amnezia/xray/server.new.json" in deploy
    assert "-p 8443:8443/tcp -p 8443:8443/udp" in deploy
    assert "docker network connect amnezia-dns-net" in deploy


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


def test_bootstrap_script_waits_for_locks_and_installs_runtime_dependencies() -> None:
    script = bootstrap.ensure_docker_script()
    assert "cloud-init status --wait" in script
    assert "DPkg::Lock::Timeout=300" in script
    assert "dpkg --configure -a" in script
    assert "Could not get lock" in script
    assert "ca-certificates curl gnupg iproute2 iptables procps python3" in script
    assert "docker.io" in script
    assert "Docker daemon is not running after installation" in script
    assert "/etc/sysctl.d/99-amnezia-dashboard.conf" in script
    assert "::BOOTSTRAP_READY::" in script


def test_provision_server_bootstraps_first_and_fails_fast(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    calls: list[str] = []
    monkeypatch.setattr(
        services._bootstrap,
        "ensure_docker",
        lambda server: calls.append("bootstrap") or (_ for _ in ()).throw(
            AppError("E: Could not get lock /var/lib/dpkg/lock-frontend")
        ),
    )
    monkeypatch.setattr(
        services._awg_mod,
        "probe_server",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("awg should not run after bootstrap failure")),
    )
    monkeypatch.setattr(
        services._enforcement_mod,
        "push_server_policy",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("enforcer should not run after bootstrap failure")),
    )
    monkeypatch.setattr(services, "get_server_services", lambda db_path, server_id: {"server_id": server_id})
    progress: list[tuple[int, str]] = []
    result = services.provision_server(
        tower_db,
        sid,
        ["awg", "dns"],
        progress=lambda pct, msg: progress.append((pct, msg)),
    )
    assert calls == ["bootstrap"]
    assert result["ok"] is False
    assert result["results"]["bootstrap"]["ok"] is False
    assert "lock" in result["results"]["bootstrap"]["error"].lower()
    assert result["results"]["awg"]["ok"] is False
    assert "Server preparation failed" in result["results"]["awg"]["error"]
    assert result["results"]["dns"]["ok"] is False
    assert "Server preparation failed" in result["results"]["dns"]["error"]
    assert result["results"]["xray"]["skipped"] is True
    assert result["results"]["enforcement"]["ok"] is False
    assert progress[0][1].startswith("Preparing server packages")


def test_provision_server_runs_bootstrap_before_installers(tower_db: str, monkeypatch) -> None:
    sid = create_server(tower_db)
    order: list[str] = []
    monkeypatch.setattr(
        services._bootstrap,
        "ensure_docker",
        lambda server: order.append("bootstrap") or "::BOOTSTRAP_READY::",
    )
    monkeypatch.setattr(
        services._awg_mod,
        "probe_server",
        lambda db_path, server_id: {"container_exists": False},
    )
    monkeypatch.setattr(
        services._awg_mod,
        "install_server",
        lambda db_path, server_id: order.append("awg-install") or {"ok": True},
    )
    monkeypatch.setattr(
        services,
        "_probe_containers",
        lambda server: {"docker": True, "docker_version": "29", "containers": {}},
    )
    monkeypatch.setattr(
        services,
        "install_dns",
        lambda db_path, server_id: order.append("dns-install") or {"ok": True},
    )
    monkeypatch.setattr(
        services._enforcement_mod,
        "push_server_policy",
        lambda db_path, server_id: order.append("enforcer") or {"ok": True},
    )
    monkeypatch.setattr(services, "get_server_services", lambda db_path, server_id: {"server_id": server_id})
    result = services.provision_server(tower_db, sid, ["awg", "dns"])
    assert result["ok"] is True
    assert order == ["bootstrap", "awg-install", "dns-install", "enforcer"]
    assert result["results"]["bootstrap"] == {"ok": True, "message": "Server packages and Docker ready"}
    assert result["results"]["awg"]["message"] == "AmneziaWG installed"
    assert result["results"]["dns"]["message"] == "Amnezia DNS installed"


def test_cloudflare_worker_deploy_error_adds_scope_hint(monkeypatch) -> None:
    def deny(*args, **kwargs):
        raise AppError("No access to the specified resource.", 403)

    monkeypatch.setattr(cloudflare, "_cf_request", deny)
    with pytest.raises(AppError) as exc_info:
        cloudflare._cf_deploy_worker("token", "account123", "worker-name", "export default {}")
    assert "Workers Scripts" in exc_info.value.message
    assert "403" == str(exc_info.value.status)
