"""Ported legacy management tests (AWG/Xray configs and Cloudflare helpers)."""
from __future__ import annotations

import base64
import json
import struct
import zlib

from backend.infrastructure import awg, cloudflare, core, xray


def _decode_vpn_url(vpn_url: str) -> tuple[bytes, bytes, dict]:
    raw = base64.urlsafe_b64decode(vpn_url[6:] + "==")
    length = struct.unpack(">I", raw[:4])[0]
    assert length > 0
    payload = json.loads(zlib.decompress(raw[4:]))
    return raw, raw[4:], payload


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
    assert "AllowedIPs = 0.0.0.0/0, ::/0" in cfg["native_config"]
    assert cfg["vpn_url"].startswith("vpn://")
    raw, compressed, payload = _decode_vpn_url(cfg["vpn_url"])
    assert len(raw[4:]) > 0
    last = json.loads(payload["containers"][0]["awg"]["last_config"])
    assert last["client_priv_key"] == "client-priv"
    assert last["hostName"] == "203.0.113.1"
    assert last["port"] == 37699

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
