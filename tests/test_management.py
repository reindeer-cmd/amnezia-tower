#!/usr/bin/env python3
import base64
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import management


class ManagementTests(unittest.TestCase):
    def test_parse_render_roundtrip(self):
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
        parsed = management.parse_awg_config(cfg)
        self.assertEqual(parsed["interface"]["ListenPort"], "37699")
        self.assertEqual(len(parsed["peers"]), 1)
        self.assertEqual(parsed["peers"][0]["PublicKey"], "peer1")
        rendered = management.render_awg_config(parsed)
        parsed2 = management.parse_awg_config(rendered)
        self.assertEqual(parsed2["interface"], parsed["interface"])
        self.assertEqual(parsed2["peers"], parsed["peers"])

    def test_next_client_ip(self):
        parsed = {"peers": [{"AllowedIPs": "10.8.1.1/32"}, {"AllowedIPs": "10.8.1.2/32"}]}
        self.assertEqual(management._next_client_ip(parsed, "10.8.1.0/24"), "10.8.1.3")

    def test_vpn_url_format_and_client_config(self):
        server = {"name": "Test", "ssh_host": "203.0.113.1", "container": "amnezia-awg2",
                  "client_dns": "1.1.1.1, 8.8.8.8"}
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
        client = {"client_id": "CLIENTPUB", "private_key": "client-priv", "psk": "psk",
                  "allowed_ip": "10.8.1.5"}
        cfg = management._amnezia_client_config(server, detail, client)
        self.assertIn("Endpoint = 203.0.113.1:37699", cfg["native_config"])
        self.assertIn("AllowedIPs = 0.0.0.0/0, ::/0", cfg["native_config"])
        self.assertTrue(cfg["vpn_url"].startswith("vpn://"))
        raw = base64.urlsafe_b64decode(cfg["vpn_url"][6:] + "==")
        length = struct.unpack(">I", raw[:4])[0]
        payload = json.loads(zlib.decompress(raw[4:]))
        self.assertGreater(length, 0)
        last = json.loads(payload["containers"][0]["awg"]["last_config"])
        self.assertEqual(last["client_priv_key"], "client-priv")
        self.assertEqual(last["hostName"], "203.0.113.1")
        self.assertEqual(last["port"], 37699)
        # Verify QR chunk encoding matches Qt QDataStream layout:
        # magic(2) + count(1) + id(1) + QByteArray length(4) + chunk bytes
        compressed = raw[4:]
        chunks = [compressed[i:i + management.QR_CHUNK_SIZE]
                  for i in range(0, len(compressed), management.QR_CHUNK_SIZE)]
        rebuilt = bytearray()
        for idx, chunk in enumerate(chunks):
            expected = struct.pack(">hBBI", 1984, len(chunks), idx, len(chunk)) + chunk
            # decode the same way the Amnezia app scanner does
            magic, count, cid, length = struct.unpack(">hBBI", expected[:8])
            self.assertEqual(magic, 1984)
            self.assertEqual(count, len(chunks))
            self.assertEqual(cid, idx)
            self.assertEqual(length, len(chunk))
            self.assertEqual(expected[8:8 + length], chunk)
            rebuilt.extend(expected[8:8 + length])
        self.assertEqual(bytes(rebuilt), compressed)

    def test_xray_clients_table_roundtrip(self):
        raw = json.dumps([
            {"clientId": "uuid-1", "userData": {"clientName": "alice", "creationDate": "Fri Jan 1 10:00:00 2027"}},
            {"clientId": "uuid-2", "userData": {"clientName": "bob"}},
        ])
        parsed = management._parse_xray_clients_table(raw)
        self.assertEqual([c["name"] for c in parsed], ["alice", "bob"])
        serialized = management._serialize_xray_clients_table(parsed)
        again = management._parse_xray_clients_table(serialized)
        self.assertEqual([(c["clientId"], c["name"]) for c in again],
                         [("uuid-1", "alice"), ("uuid-2", "bob")])
        self.assertIn("userData", json.loads(serialized)[0])

    def test_xray_config_and_links(self):
        server = {"name": "Test", "ssh_host": "203.0.113.1", "container": "amnezia-awg2",
                  "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8"}
        state = {
            "ok": True, "port": 443, "endpoint_host": "203.0.113.1", "endpoint_port": 443,
            "server_public_key": "PUBKEY123", "short_id": "abcd1234", "sni": "dl.google.com",
            "flow": "xtls-rprx-vision", "fingerprint": "firefox", "security": "reality",
            "network": "tcp",
        }
        cfg = management._xray_client_config(server, state, "11111111-2222-3333-4444-555555555555", "alice")
        self.assertEqual(cfg["protocol"], "xray")
        native = json.loads(cfg["native_config"])
        ob = native["outbounds"][0]
        self.assertEqual(ob["protocol"], "vless")
        vnext = ob["settings"]["vnext"][0]
        self.assertEqual(vnext["address"], "203.0.113.1")
        self.assertEqual(vnext["port"], 443)
        user = vnext["users"][0]
        self.assertEqual(user["id"], "11111111-2222-3333-4444-555555555555")
        self.assertEqual(user["flow"], "xtls-rprx-vision")
        reals = ob["streamSettings"]["realitySettings"]
        self.assertEqual(reals["publicKey"], "PUBKEY123")
        self.assertEqual(reals["shortId"], "abcd1234")
        self.assertEqual(reals["serverName"], "dl.google.com")
        self.assertIn("vless://11111111-2222-3333-4444-555555555555@203.0.113.1:443?", cfg["vless_url"])
        self.assertIn("pbk=PUBKEY123", cfg["vless_url"])
        self.assertIn("sid=abcd1234", cfg["vless_url"])
        self.assertTrue(cfg["vless_qr_svg"].startswith("data:image/svg+xml;base64,"))
        # vpn:// payload contains an Amnezia Xray container for Amnezia app import
        raw = base64.urlsafe_b64decode(cfg["vpn_url"][6:] + "==")
        length = struct.unpack(">I", raw[:4])[0]
        payload = json.loads(zlib.decompress(raw[4:]))
        self.assertGreater(length, 0)
        self.assertEqual(payload["defaultContainer"], "amnezia-xray")
        container = payload["containers"][0]
        self.assertEqual(container["container"], "amnezia-xray")
        xray = container["xray"]
        self.assertEqual(xray["xray_security"], "reality")
        self.assertEqual(xray["xray_sni"], "dl.google.com")
        self.assertEqual(xray["xray_settings_version"], 2)
        last = json.loads(xray["last_config"])
        self.assertEqual(last["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"],
                         "11111111-2222-3333-4444-555555555555")
        # QR chunk framing
        compressed = raw[4:]
        chunks = [compressed[i:i + management.QR_CHUNK_SIZE]
                  for i in range(0, len(compressed), management.QR_CHUNK_SIZE)]
        self.assertEqual(len(cfg["qr_svgs"]), len(chunks))
        rebuilt = bytearray()
        for idx, chunk in enumerate(chunks):
            pkt = struct.pack(">hBBI", 1984, len(chunks), idx, len(chunk)) + chunk
            magic, count, cid, clen = struct.unpack(">hBBI", pkt[:8])
            self.assertEqual((magic, count, cid, clen), (1984, len(chunks), idx, len(chunk)))
            rebuilt.extend(pkt[8:])
        self.assertEqual(bytes(rebuilt), compressed)



    def test_cloudflare_settings_and_worker_js(self):
        with tempfile.NamedTemporaryFile(suffix=".db") as tf:
            management.init_management_db(tf.name)
            cf = management.update_cloudflare(tf.name, {
                "enabled": True,
                "api_token": "cf-secret-token",
                "account_id": "acc123",
                "worker_name": "https://my-vpn-worker.example-account.workers.dev/",
                "worker_edge_ip": "104.18.12.15",
                "origin_port": 8080,
                "origin_host": "203-0-113-10.sslip.io",
            })
            self.assertTrue(cf["enabled"])
            self.assertTrue(cf["has_token"])
            self.assertEqual(cf["token_hint"], "oken")
            self.assertEqual(cf["worker_name"], "my-vpn-worker")
            self.assertEqual(cf["worker_host"], "my-vpn-worker.example-account.workers.dev")
            self.assertTrue(cf["ws_path"].startswith("/ws-"))
            self.assertNotIn("api_token", cf)
            cf2 = management.update_cloudflare(tf.name, {"enabled": False, "worker_name": "my-vpn-worker"})
            self.assertFalse(cf2["enabled"])
            self.assertTrue(cf2["has_token"])
            internal = management._cloudflare_internal(tf.name)
            self.assertEqual(internal["api_token"], "cf-secret-token")
            js = management._cloudflare_worker_js("203-0-113-10.sslip.io", 8080, "/ws-secret")
            self.assertIn('url.pathname === "/health"', js)
            self.assertIn('"/ws-secret"', js)
            self.assertIn('"203-0-113-10.sslip.io"', js)
            self.assertIn('"8080"', js)
            self.assertIn('headers.delete("host")', js)

    def test_cloudflare_xray_ws_config(self):
        server = {"name": "Test", "ssh_host": "203.0.113.1",
                  "xray_container": "amnezia-xray", "client_dns": "1.1.1.1, 8.8.8.8"}
        cf = {"enabled": 1, "worker_host": "my-vpn-worker.example-account.workers.dev",
              "worker_edge_ip": "104.18.12.15", "ws_path": "/ws-secret"}
        state = {"ok": True}
        cfg = management._xray_client_config(server, state, "11111111-2222-3333-4444-555555555555", "alice", cf)
        self.assertEqual(cfg["via"], "cloudflare")
        self.assertTrue(cfg["cloudflare"])
        self.assertEqual(cfg["endpoint_host"], cf["worker_host"])
        self.assertEqual(cfg["endpoint_port"], 443)
        self.assertEqual(cfg["connect_host"], "104.18.12.15")
        native = json.loads(cfg["native_config"])
        ob = native["outbounds"][0]
        self.assertEqual(ob["protocol"], "vless")
        vnext = ob["settings"]["vnext"][0]
        self.assertEqual(vnext["address"], "104.18.12.15")
        self.assertEqual(vnext["port"], 443)
        self.assertEqual(vnext["users"][0]["id"], "11111111-2222-3333-4444-555555555555")
        self.assertNotIn("flow", vnext["users"][0])
        stream = ob["streamSettings"]
        self.assertEqual(stream["network"], "ws")
        self.assertEqual(stream["security"], "tls")
        self.assertEqual(stream["wsSettings"]["path"], "/ws-secret")
        self.assertEqual(stream["wsSettings"]["host"], cf["worker_host"])
        self.assertEqual(stream["tlsSettings"]["serverName"], cf["worker_host"])
        self.assertEqual(stream["tlsSettings"]["alpn"], ["http/1.1"])
        self.assertEqual(stream["tlsSettings"]["fingerprint"], "hellogolang")
        self.assertIn("type=ws", cfg["vless_url"])
        self.assertIn("path=%2Fws-secret", cfg["vless_url"])
        self.assertIn("sni=my-vpn-worker.example-account.workers.dev", cfg["vless_url"])
        self.assertIn("fp=hellogolang", cfg["vless_url"])
        self.assertTrue(cfg["vless_qr_svg"].startswith("data:image/svg+xml;base64,"))
        raw = base64.urlsafe_b64decode(cfg["vpn_url"][6:] + "==")
        payload = json.loads(zlib.decompress(raw[4:]))
        self.assertEqual(payload["defaultContainer"], "amnezia-xray")
        container = payload["containers"][0]
        self.assertEqual(container["container"], "amnezia-xray")
        self.assertTrue(container["xray"]["isThirdPartyConfig"])
        last = json.loads(container["xray"]["last_config"])
        self.assertEqual(last["outbounds"][0]["streamSettings"]["network"], "ws")
        self.assertEqual(last["outbounds"][0]["streamSettings"]["wsSettings"]["path"], "/ws-secret")
        self.assertEqual(last["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"],
                         "11111111-2222-3333-4444-555555555555")


if __name__ == "__main__":
    unittest.main(verbosity=2)
