"""Backend management tests (AWG/Xray configs and Cloudflare helpers)."""
from __future__ import annotations

import base64
import json
import struct
import zlib
from types import SimpleNamespace

import pytest

from backend.domain.errors import AppError
from backend.infrastructure import awg, cloudflare, core, xray


def _decode_vpn_url(vpn_url: str) -> tuple[bytes, bytes, dict]:
    raw = base64.urlsafe_b64decode(vpn_url[6:] + "==")
    length = struct.unpack(">I", raw[:4])[0]
    assert length > 0
    payload = json.loads(zlib.decompress(raw[4:]))
    return raw, raw[4:], payload


def test_validate_server_payload_supports_local_key_auth() -> None:
    base = {
        "name": "Key Server",
        "ssh_host": "203.0.113.10",
        "ssh_port": 22,
        "ssh_user": "root",
    }
    key_payload = core._validate_server_payload({**base, "ssh_auth": "key"})
    assert key_payload["ssh_auth"] == "key"
    assert key_payload["ssh_password"] == ""
    assert core._server_public(key_payload)["ssh_auth"] == "key"
    assert core._server_public(key_payload)["has_password"] is False

    with pytest.raises(AppError, match="SSH password is required"):
        core._validate_server_payload({**base, "ssh_auth": "password"})

    existing_password = core._validate_server_payload({**base, "ssh_password": "secret"})
    kept = core._validate_server_payload({**existing_password, "name": "Renamed"}, existing=existing_password)
    assert kept["ssh_password"] == "secret"
    switched = core._validate_server_payload({**existing_password, "ssh_auth": "key"}, existing=existing_password)
    assert switched["ssh_auth"] == "key"
    assert switched["ssh_password"] == ""


def test_ssh_config_args_skips_foreign_owned_or_insecure_config(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    config = ssh_dir / "config"
    config.write_text("Host *\n", encoding="utf-8")
    config.chmod(0o600)
    assert core._ssh_config_args() == []

    config.chmod(0o666)
    assert core._ssh_config_args() == ["-F", "/dev/null"]

    config.chmod(0o600)
    monkeypatch.setattr(core.os, "geteuid", lambda: 123456)
    assert core._ssh_config_args() == ["-F", "/dev/null"]


def test_run_ssh_uses_password_or_local_key_auth(monkeypatch) -> None:
    calls: list[tuple[list[str], dict, str]] = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["env"], kwargs["input"]))
        return SimpleNamespace(returncode=0, stdout="OK\n", stderr="")

    monkeypatch.setattr(core.subprocess, "run", fake_run)
    monkeypatch.setattr(core, "_agent_socket", lambda: None)

    password_server = {
        "ssh_host": "203.0.113.10", "ssh_port": 22, "ssh_user": "root",
        "ssh_auth": "password", "ssh_password": "secret",
    }
    assert core._run_ssh(password_server, "echo hi\n") == "OK\n"
    cmd, env, script = calls[-1]
    assert cmd[0] == "sshpass"
    assert env["SSHPASS"] == "secret"
    assert "-o" in cmd and script == "echo hi\n"

    key_server = {**password_server, "ssh_auth": "key", "ssh_password": ""}
    assert core._run_ssh(key_server, "echo key\n") == "OK\n"
    cmd, env, _ = calls[-1]
    assert cmd[0] == "ssh"
    assert "sshpass" not in cmd
    assert "BatchMode=yes" in cmd
    assert "PreferredAuthentications=publickey" in cmd
    assert "SSHPASS" not in env


def test_awg_defaults_keep_handshake_compatible_with_older_clients() -> None:
    params = awg._default_awg_params()
    assert params["RandomTrailers"] == "off"
    assert params["DisableCookies"] == "off"
    assert params["HeaderProtectionKey"]


def test_awg_start_uses_go_userspace_and_private_permissions() -> None:
    template = awg.INSTALL_START_TEMPLATE
    assert "export WG_PROCESS_FOREGROUND=1" not in template
    assert "unset WG_PROCESS_FOREGROUND" in template
    assert "WG_QUICK_USERSPACE_IMPLEMENTATION=amneziawg-go" in template
    assert "chmod 700 /opt/amnezia/awg" in template
    assert "chmod 600 /opt/amnezia/awg/awg0.conf" in template
    assert 'awg-quick up /opt/amnezia/awg/awg0.conf' in template
    assert "ip link add" not in template


def test_parse_render_roundtrip() -> None:
    cfg = """[Interface]
PrivateKey = abc
Address = 10.8.1.0/24
ListenPort = 37699
Jc = 5
Jmin = 10
Jmax = 50
S1 = 12
S2 = 12
S3 = 12
S4 = 12
H1 = 1
H2 = 2
H3 = 3
H4 = 4
RandomTrailers = on
DisableCookies = on

[Peer]
PublicKey = peer1
PresharedKey = psk1
AllowedIPs = 10.8.1.1/32
"""
    parsed = awg.parse_awg_config(cfg)
    assert parsed["interface"]["ListenPort"] == "37699"
    assert len(parsed["peers"]) == 1
    assert parsed["peers"][0]["PublicKey"] == "peer1"
    rendered = awg.render_awg_config(parsed)
    parsed2 = awg.parse_awg_config(rendered)
    assert parsed2["interface"] == parsed["interface"]
    assert parsed2["peers"] == parsed["peers"]


def test_next_client_ip() -> None:
    parsed = {"peers": [{"AllowedIPs": "10.8.1.1/32"}, {"AllowedIPs": "10.8.1.2/32"}]}
    assert awg._next_client_ip(parsed, "10.8.1.0/24") == "10.8.1.3"


def test_vpn_url_format_and_client_config() -> None:
    server = {
        "name": "Test", "ssh_host": "203.0.113.1", "container": "amnezia-awg2",
        "client_dns": "1.1.1.1, 8.8.8.8",
    }
    detail = {
        "listen_port": 37699,
        "server_public_key": "SERVERPUB",
        "subnet_address": "10.8.1.0",
        "subnet_cidr": 24,
        "interface": {
            "PrivateKey": "server-priv", "Address": "10.8.1.0/24", "ListenPort": "37699",
            "Jc": "5", "Jmin": "10", "Jmax": "50", "S1": "12", "S2": "12", "S3": "12", "S4": "12",
            "H1": "1", "H2": "2", "H3": "3", "H4": "4",
            "HeaderProtectionKey": "hpk", "RandomTrailers": "on", "DisableCookies": "on",
        },
    }
    client = {"client_id": "CLIENTPUB", "private_key": "client-priv", "psk": "psk", "allowed_ip": "10.8.1.5"}
    cfg = awg._amnezia_client_config(server, detail, client)
    assert "Endpoint = 203.0.113.1:37699" in cfg["native_config"]
    assert "AllowedIPs = 0.0.0.0/0\n" in cfg["native_config"]
    assert "PersistentKeepalive = 25\n" in cfg["native_config"]
    assert "PersistentKeepalive = 25-35" not in cfg["native_config"]
    assert "MTU = 1280\n" in cfg["native_config"]
    assert cfg["vpn_url"].startswith("vpn://")
    raw, compressed, payload = _decode_vpn_url(cfg["vpn_url"])
    assert len(raw[4:]) > 0
    last = json.loads(payload["containers"][0]["awg"]["last_config"])
    assert last["client_priv_key"] == "client-priv"
    assert last["hostName"] == "203.0.113.1"
    assert last["port"] == 37699
    assert last["persistent_keep_alive"] == "25"
    assert last["mtu"] == "1280"

    chunks = [compressed[i:i + core.QR_CHUNK_SIZE] for i in range(0, len(compressed), core.QR_CHUNK_SIZE)]
    rebuilt = bytearray()
    for idx, chunk in enumerate(chunks):
        expected = struct.pack(">hBBI", 1984, len(chunks), idx, len(chunk)) + chunk
        magic, count, cid, length = struct.unpack(">hBBI", expected[:8])
        assert (magic, count, cid, length) == (1984, len(chunks), idx, len(chunk))
        assert expected[8:8 + length] == chunk
        rebuilt.extend(expected[8:8 + length])
    assert bytes(rebuilt) == compressed


def test_xray_clients_table_roundtrip() -> None:
    raw = json.dumps(
        [
            {"clientId": "uuid-1", "userData": {"clientName": "alice", "creationDate": "Fri Jan 1 10:00:00 2027"}},
            {"clientId": "uuid-2", "userData": {"clientName": "bob"}},
        ]
    )
    parsed = xray._parse_xray_clients_table(raw)
    assert [c["name"] for c in parsed] == ["alice", "bob"]
    serialized = xray._serialize_xray_clients_table(parsed)
    again = xray._parse_xray_clients_table(serialized)
    assert [(c["clientId"], c["name"]) for c in again] == [("uuid-1", "alice"), ("uuid-2", "bob")]
    assert "userData" in json.loads(serialized)[0]


def test_xray_config_and_links() -> None:
    server = {
        "name": "Test", "ssh_host": "203.0.113.1", "container": "amnezia-awg2",
        "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8",
    }
    state = {
        "ok": True, "port": 443, "endpoint_host": "203.0.113.1", "endpoint_port": 443,
        "server_public_key": "PUBKEY123", "short_id": "abcd1234", "sni": "dl.google.com",
        "flow": "xtls-rprx-vision", "fingerprint": "firefox", "security": "reality",
        "network": "tcp",
    }
    cfg = xray._xray_client_config(server, state, "11111111-2222-3333-4444-555555555555", "alice")
    assert cfg["protocol"] == "xray"
    native = json.loads(cfg["native_config"])
    ob = native["outbounds"][0]
    assert ob["protocol"] == "vless"
    vnext = ob["settings"]["vnext"][0]
    assert vnext["address"] == "203.0.113.1"
    assert vnext["port"] == 443
    user = vnext["users"][0]
    assert user["id"] == "11111111-2222-3333-4444-555555555555"
    assert user["flow"] == "xtls-rprx-vision"
    reals = ob["streamSettings"]["realitySettings"]
    assert reals["publicKey"] == "PUBKEY123"
    assert reals["shortId"] == "abcd1234"
    assert reals["serverName"] == "dl.google.com"
    assert "vless://11111111-2222-3333-4444-555555555555@203.0.113.1:443?" in cfg["vless_url"]
    assert "pbk=PUBKEY123" in cfg["vless_url"]
    assert "sid=abcd1234" in cfg["vless_url"]
    assert cfg["vless_qr_svg"].startswith("data:image/svg+xml;base64,")

    _raw, compressed, payload = _decode_vpn_url(cfg["vpn_url"])
    assert payload["defaultContainer"] == "amnezia-xray"
    container = payload["containers"][0]
    assert container["container"] == "amnezia-xray"
    xray_cfg = container["xray"]
    assert xray_cfg["xray_security"] == "reality"
    assert xray_cfg["xray_sni"] == "dl.google.com"
    assert xray_cfg["xray_settings_version"] == 2
    last = json.loads(xray_cfg["last_config"])
    assert last["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"] == "11111111-2222-3333-4444-555555555555"
    chunks = [compressed[i:i + core.QR_CHUNK_SIZE] for i in range(0, len(compressed), core.QR_CHUNK_SIZE)]
    assert len(cfg["qr_svgs"]) == len(chunks)


def test_xray_config_modes_and_preserved_clients() -> None:
    cfg = xray.normalize_xray_config({})
    assert cfg["transport"] == "raw"
    assert cfg["security"] == "reality"
    assert cfg["flow"] == "xtls-rprx-vision"
    assert cfg["port"] == 443
    assert cfg["xhttp_mode"] == "stream-one"

    keys = {
        "uuid": "uuid-1",
        "private_key": "priv",
        "public_key": "pub",
        "short_id": "abcd1234",
        "tls_fingerprint": "",
    }
    existing = {
        "inbounds": [{
            "protocol": "vless",
            "settings": {"clients": [{"id": "uuid-1"}, {"id": "uuid-2", "flow": "old"}]},
        }]
    }
    server_cfg = xray.build_xray_server_config(cfg, keys, existing)
    ib = server_cfg["inbounds"][0]
    assert ib["port"] == 443
    assert ib["streamSettings"]["network"] == "tcp"
    assert ib["streamSettings"]["security"] == "reality"
    assert ib["streamSettings"]["realitySettings"]["dest"] == "dl.google.com:443"
    assert ib["streamSettings"]["realitySettings"]["privateKey"] == "priv"
    clients = ib["settings"]["clients"]
    assert [c["id"] for c in clients] == ["uuid-1", "uuid-2"]
    assert all(c["flow"] == "xtls-rprx-vision" for c in clients)

    xhttp_cfg = xray.normalize_xray_config(
        {
            "transport": "xhttp",
            "security": "none",
            "port": 8443,
            "sni": "www.example.com",
            "fingerprint": "chrome",
            "xhttp_mode": "packet-up",
            "xhttp_host": "cdn.example.com",
            "xhttp_path": "ws",
        }
    )
    assert xhttp_cfg["flow"] == ""
    xhttp_server = xray.build_xray_server_config(xhttp_cfg, keys, existing)
    stream = xhttp_server["inbounds"][0]["streamSettings"]
    assert stream["network"] == "xhttp"
    assert stream["security"] == "none"
    assert stream["xhttpSettings"]["mode"] == "packet-up"
    assert stream["xhttpSettings"]["host"] == "cdn.example.com"
    assert stream["xhttpSettings"]["path"] == "/ws"

    server = {
        "name": "Test", "ssh_host": "203.0.113.1",
        "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8",
    }
    state = {
        "ok": True, "port": 8443, "endpoint_host": "203.0.113.1", "endpoint_port": 8443,
        "server_public_key": "", "short_id": "abcd1234", "sni": "www.example.com",
        "flow": "", "fingerprint": "firefox", "security": "none", "network": "xhttp",
        "transport": "xhttp", "alpn": "h2", "xhttp_mode": "packet-up",
        "xhttp_host": "cdn.example.com", "xhttp_path": "/ws",
        "xhttp_disable_grpc": True, "xhttp_disable_sse": True,
    }
    client = xray._xray_client_config(
        server, state, "uuid-1", "alice", service_cfg=xhttp_cfg
    )
    native = json.loads(client["native_config"])
    client_stream = native["outbounds"][0]["streamSettings"]
    assert client_stream["network"] == "xhttp"
    assert client_stream["security"] == "none"
    assert client_stream["xhttpSettings"]["mode"] == "packet-up"
    assert client_stream["xhttpSettings"]["host"] == "cdn.example.com"
    assert client_stream["xhttpSettings"]["path"] == "/ws"
    assert "type=xhttp" in client["vless_url"]
    assert "path=%2Fws" in client["vless_url"]
    _, _, payload = _decode_vpn_url(client["vpn_url"])
    xray_meta = payload["containers"][0]["xray"]
    assert xray_meta["xray_transport"] == "xhttp"
    assert xray_meta["xhttp"]["xhttp_host"] == "cdn.example.com"
    assert xray_meta["xhttp"]["xhttp_mode"] == "packet-up"

    mkcp_cfg = xray.normalize_xray_config({"transport": "mkcp", "security": "tls", "sni": "www.example.com"})
    assert mkcp_cfg["security"] == "tls"
    with pytest.raises(AppError, match="REALITY is not supported"):
        xray.normalize_xray_config({"transport": "mkcp", "security": "reality"})
    with pytest.raises(AppError, match="Xray release"):
        xray.normalize_xray_config({"release": "latest"})


def test_cloudflare_settings_and_worker_js(tower_db: str) -> None:
    cf = cloudflare.update_cloudflare(
        tower_db,
        {
            "enabled": True,
            "api_token": "cf-secret-token",
            "account_id": "acc123",
            "worker_name": "https://my-vpn-worker.example-account.workers.dev/",
            "worker_edge_ip": "104.18.12.15",
            "origin_port": 8080,
            "origin_host": "203-0-113-10.sslip.io",
        },
    )
    assert cf["enabled"] is True
    assert cf["has_token"] is True
    assert cf["token_hint"] == "oken"
    assert cf["worker_name"] == "my-vpn-worker"
    assert cf["worker_host"] == "my-vpn-worker.example-account.workers.dev"
    assert cf["ws_path"].startswith("/ws-")
    assert "api_token" not in cf

    cf2 = cloudflare.update_cloudflare(tower_db, {"enabled": False, "worker_name": "my-vpn-worker"})
    assert cf2["enabled"] is False
    assert cf2["has_token"] is True
    internal = cloudflare._cloudflare_internal(tower_db)
    assert internal["api_token"] == "cf-secret-token"
    js = cloudflare._cloudflare_worker_js("203-0-113-10.sslip.io", 8080, "/ws-secret")
    assert 'url.pathname === "/health"' in js
    assert '"/ws-secret"' in js
    assert '"203-0-113-10.sslip.io"' in js
    assert '"8080"' in js
    assert 'headers.delete("host")' in js


def test_cloudflare_per_server_agent_auto_routes_xray(tower_db: str) -> None:
    full = {
        "api_token": "cf-secret-token",
        "account_id": "acc123",
        "worker_name": "my-vpn-worker",
        "worker_host": "my-vpn-worker.example-account.workers.dev",
        "ws_path": "/ws-auto",
    }
    # A complete per-server agent is used automatically even if the stored
    # enabled flag was false (e.g. saved before auto-routing existed).
    cloudflare._service_save_config(
        tower_db, 1, "cloudflare",
        {**full, "enabled": 0, "origin_port": 8080}, enabled=False,
    )
    internal = cloudflare._cloudflare_internal(tower_db, 1)
    assert internal["enabled"] == 1
    public = cloudflare.get_cloudflare(tower_db, 1)
    assert public["ready"] is True
    assert public["config_ready"] is True

    saved = cloudflare.update_cloudflare(tower_db, full, server_id=1)
    assert saved["enabled"] is True
    assert saved["config_ready"] is True

    server = {
        "name": "Test", "ssh_host": "203.0.113.1",
        "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8",
    }
    cfg = xray._xray_client_config(
        server, {"ok": True},
        "11111111-2222-3333-4444-555555555555", "alice", internal,
    )
    assert cfg["via"] == "cloudflare"
    assert cfg["endpoint_host"] == full["worker_host"]
    assert full["worker_host"] in cfg["vless_url"]
    _raw, _compressed, payload = _decode_vpn_url(cfg["vpn_url"])
    last = json.loads(payload["containers"][0]["xray"]["last_config"])
    assert last["outbounds"][0]["settings"]["vnext"][0]["address"] == full["worker_host"]


def test_cloudflare_worker_upload_includes_module_filename(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_request(token, method, path, payload=None, raw_data=None,
                     content_type=None, timeout=35):
        captured.update(method=method, path=path, raw_data=raw_data,
                        content_type=content_type)
        return {"success": True}

    monkeypatch.setattr(cloudflare, "_cf_request", fake_request)
    cloudflare._cf_deploy_worker("token", "account123", "worker-name", "export default {}")
    body = captured["raw_data"]
    assert isinstance(body, bytes)
    assert b'name="worker.js"; filename="worker.js"' in body


def test_cloudflare_test_detects_stale_worker_path(tower_db: str, monkeypatch) -> None:
    cloudflare.update_cloudflare(tower_db, {
        "enabled": True,
        "api_token": "cf-secret-token",
        "account_id": "acc123",
        "worker_name": "my-vpn-worker",
        "worker_host": "my-vpn-worker.example-account.workers.dev",
        "ws_path": "/ws-current",
    })
    calls: list[str] = []

    def stale_get(url: str, timeout: int = 12) -> tuple[int, str]:
        calls.append(url)
        return (200, "worker-ok") if url.endswith("/health") else (404, "Not found")

    monkeypatch.setattr(cloudflare, "_cloudflare_get", stale_get)
    res = cloudflare.cloudflare_test(tower_db)
    assert res["ok"] is False
    assert res["path_ok"] is False
    assert res["path_status"] == 404
    assert calls == [
        "https://my-vpn-worker.example-account.workers.dev/health",
        "https://my-vpn-worker.example-account.workers.dev/ws-current",
    ]

    def good_get(url: str, timeout: int = 12) -> tuple[int, str]:
        return (200, "worker-ok") if url.endswith("/health") else (400, "Bad Request")

    monkeypatch.setattr(cloudflare, "_cloudflare_get", good_get)
    res = cloudflare.cloudflare_test(tower_db)
    assert res["ok"] is True
    assert res["path_ok"] is True
    assert res["path_status"] == 400


def test_cloudflare_xray_ws_config() -> None:
    server = {
        "name": "Test", "ssh_host": "203.0.113.1",
        "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8",
    }
    cf = {
        "enabled": 1,
        "worker_host": "my-vpn-worker.example-account.workers.dev",
        "worker_edge_ip": "104.18.12.15",
        "ws_path": "/ws-secret",
    }
    state = {"ok": True}
    cfg = xray._xray_client_config(server, state, "11111111-2222-3333-4444-555555555555", "alice", cf)
    assert cfg["via"] == "cloudflare"
    assert cfg["cloudflare"]
    assert cfg["endpoint_host"] == cf["worker_host"]
    assert cfg["endpoint_port"] == 443
    assert cfg["connect_host"] == "104.18.12.15"
    native = json.loads(cfg["native_config"])
    ob = native["outbounds"][0]
    assert ob["protocol"] == "vless"
    vnext = ob["settings"]["vnext"][0]
    assert vnext["address"] == "104.18.12.15"
    assert vnext["port"] == 443
    assert vnext["users"][0]["id"] == "11111111-2222-3333-4444-555555555555"
    assert "flow" not in vnext["users"][0]
    stream = ob["streamSettings"]
    assert stream["network"] == "ws"
    assert stream["security"] == "tls"
    assert stream["wsSettings"]["path"] == "/ws-secret"
    assert stream["wsSettings"]["host"] == cf["worker_host"]
    assert stream["tlsSettings"]["serverName"] == cf["worker_host"]
    assert stream["tlsSettings"]["alpn"] == ["http/1.1"]
    assert stream["tlsSettings"]["fingerprint"] == "hellogolang"
    assert "type=ws" in cfg["vless_url"]
    assert "path=%2Fws-secret" in cfg["vless_url"]
    assert "sni=my-vpn-worker.example-account.workers.dev" in cfg["vless_url"]
    assert "fp=hellogolang" in cfg["vless_url"]
    assert cfg["vless_qr_svg"].startswith("data:image/svg+xml;base64,")

    _raw, _compressed, payload = _decode_vpn_url(cfg["vpn_url"])
    assert payload["defaultContainer"] == "amnezia-xray"
    container = payload["containers"][0]
    assert container["container"] == "amnezia-xray"
    assert container["xray"]["isThirdPartyConfig"]
    last = json.loads(container["xray"]["last_config"])
    assert last["outbounds"][0]["streamSettings"]["network"] == "ws"
    assert last["outbounds"][0]["streamSettings"]["wsSettings"]["path"] == "/ws-secret"
    assert last["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"] == "11111111-2222-3333-4444-555555555555"
