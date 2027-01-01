#!/usr/bin/env python3
"""Unit tests for the Amnezia VPN activity parsing, scraping and metrics."""

from __future__ import annotations

import json
import os
import shlex
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.infrastructure import activity as app  # noqa: E402
from backend.infrastructure import orm  # noqa: E402
from sqlmodel import select  # noqa: E402


def interface_line(iface: str, port: int = 37699) -> str:
    fields = [iface, "private-key", "server-public-key", str(port)] + [str(i) for i in range(1, 27)]
    return "\t".join(fields)


def peer_line(
    iface: str,
    key: str,
    endpoint: str,
    allowed_ip: str,
    handshake: int,
    rx: int,
    tx: int,
) -> str:
    return "\t".join([iface, key, "psk", endpoint, allowed_ip, str(handshake), str(rx), str(tx), "25"])


class ParserTests(unittest.TestCase):
    def test_parse_dump(self) -> None:
        now = 1_700_000_000
        text = "\n".join(
            [
                interface_line("awg0"),
                peer_line("awg0", "PEERKEYAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", "203.0.113.5:51820", "10.8.1.1/32", now - 10, 1000, 2000),
                peer_line("awg0", "PEERKEYBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=", "(none)", "10.8.1.2/32", 0, 0, 0),
            ]
        )
        parsed = app.parse_awg_dump(text)
        self.assertEqual(len(parsed["interfaces"]), 1)
        self.assertEqual(parsed["interfaces"][0]["listen_port"], 37699)
        self.assertEqual(len(parsed["peers"]), 2)
        p1 = parsed["peers"][0]
        self.assertEqual(p1["interface"], "awg0")
        self.assertEqual(p1["endpoint"], "203.0.113.5:51820")
        self.assertEqual(p1["allowed_ip"], "10.8.1.1")
        self.assertEqual(p1["latest_handshake"], now - 10)
        self.assertEqual((p1["rx"], p1["tx"]), (1000, 2000))
        p2 = parsed["peers"][1]
        self.assertIsNone(p2["endpoint"])
        self.assertEqual(p2["latest_handshake"], 0)

    def test_demux_docker_stream(self) -> None:
        def frame(stream: int, payload: bytes) -> bytes:
            return bytes([stream, 0, 0, 0]) + len(payload).to_bytes(4, "big") + payload

        data = frame(1, b"hello ") + frame(1, b"world\n") + frame(2, b"")
        self.assertEqual(app.demux_docker_stream(data), "hello world\n")
        self.assertEqual(app.demux_docker_stream(b"plain output"), "plain output")

    def test_resolve_alias(self) -> None:
        clients = [
            {"name": "Phone", "public_key": "ABCDEFGH1234", "allowed_ip": ""},
            {"name": "Laptop", "public_key": "", "allowed_ip": "10.8.1.2"},
        ]
        self.assertEqual(app.resolve_alias("ABCDEFGH1234xyz", "10.8.1.9", clients), "Phone")
        self.assertEqual(app.resolve_alias("OTHERKEY", "10.8.1.2", clients), "Laptop")
        self.assertIsNone(app.resolve_alias("OTHERKEY", "10.8.1.3", clients))

    def test_parse_clients_table(self) -> None:
        raw = json.dumps(
            [
                {
                    "clientId": "FULLPUBLICKEYONE",
                    "userData": {"clientName": "Phone", "allowed_ips": "10.8.1.1/32"},
                },
                {
                    "clientId": "FULLPUBLICKEYTWO",
                    "userData": {"clientName": "Laptop"},
                },
                {"clientId": "EMPTY", "userData": {"clientName": "  "}},
            ]
        )
        parsed = app.parse_clients_table(raw)
        self.assertEqual(
            parsed,
            [
                {"name": "Phone", "public_key": "FULLPUBLICKEYONE", "allowed_ip": "10.8.1.1"},
                {"name": "Laptop", "public_key": "FULLPUBLICKEYTWO", "allowed_ip": None},
            ],
        )
        legacy = app.parse_clients_table(
            json.dumps({"LEGACYKEY": {"clientName": "Legacy User"}})
        )
        self.assertEqual(
            legacy,
            [{"name": "Legacy User", "public_key": "LEGACYKEY", "allowed_ip": None}],
        )
        self.assertEqual(app.parse_clients_table("not json"), [])

    def test_container_clients_path(self) -> None:
        self.assertEqual(app.container_clients_path("amnezia-awg2"), "/opt/amnezia/awg/clientsTable")
        self.assertEqual(app.container_clients_path("amnezia-awg"), "/opt/amnezia/awg/clientsTable")
        self.assertEqual(app.container_clients_path("amnezia-xray"), "/opt/amnezia/xray/clientsTable")

    def test_resolve_peer_name_priority(self) -> None:
        override = [{"name": "Override", "public_key": "", "allowed_ip": "10.8.1.1"}]
        server = [{"name": "Server Name", "public_key": "FULLPUBLICKEY", "allowed_ip": "10.8.1.1"}]
        self.assertEqual(
            app.resolve_peer_name("FULLPUBLICKEY", "10.8.1.1", override, server),
            ("Override", "clients.json"),
        )
        self.assertEqual(
            app.resolve_peer_name("FULLPUBLICKEY", "10.8.1.1", [], server),
            ("Server Name", "amnezia"),
        )
        self.assertEqual(
            app.resolve_peer_name("OTHERKEY", "10.8.1.9", [], server),
            (None, "fallback"),
        )

    def test_collect_server_clients_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            table_path = os.path.join(tmp, "clientsTable")
            with open(table_path, "w", encoding="utf-8") as fh:
                json.dump(
                    [{"clientId": "KEY1", "userData": {"clientName": "Alice"}}],
                    fh,
                )
            cmd = "cat " + shlex.quote(table_path)
            with mock.patch.dict(os.environ, {"AWG_CLIENTS_COMMAND": cmd}, clear=False):
                cfg = app.Config()
                entries = app.collect_server_clients(cfg)
            self.assertEqual(entries, [{"name": "Alice", "public_key": "KEY1", "allowed_ip": None}])

            with mock.patch.dict(os.environ, {"AWG_CLIENTS_COMMAND": "false"}, clear=False):
                cfg = app.Config()
                self.assertEqual(app.collect_server_clients(cfg), [])

            missing = "cat " + shlex.quote(os.path.join(tmp, "missing"))
            with mock.patch.dict(os.environ, {"AWG_CLIENTS_COMMAND": missing}, clear=False):
                cfg = app.Config()
                self.assertEqual(app.collect_server_clients(cfg), [])


class ScrapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        app.init_db(self.db_path)
        self.now = 1_700_000_000
        self.key1 = "KEYONEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        self.key2 = "KEYTWOBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB="

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _dump(self, t1: int, rx1: int, tx1: int, hs1: int, hs2: int, rx2: int = 0, tx2: int = 0) -> str:
        return "\n".join(
            [
                interface_line("awg0"),
                peer_line("awg0", self.key1, "198.51.100.1:40000", "10.8.1.1/32", hs1, rx1, tx1),
                peer_line("awg0", self.key2, "(none)", "10.8.1.2/32", hs2, rx2, tx2),
            ]
        )

    def test_scrape_lifecycle(self) -> None:
        clients = [{"name": "Phone", "public_key": "KEYONEAA", "allowed_ip": ""}]
        conn = app.connect(self.db_path)
        try:
            res = app.scrape_once(
                conn,
                self.now,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 100, 200, self.now - 10, 0), "error": None}],
                clients,
                online_window=300,
                retention_days=30,
            )
            self.assertEqual(res["status"], 1)
            self.assertEqual(res["online"], 1)
            self.assertEqual(res["active_24h"], 1)
            self.assertEqual(res["active_30d"], 1)
            self.assertEqual(res["total_peers"], 2)

            snap = conn.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
            self.assertEqual(snap.online, 1)
            self.assertEqual(snap.total_peers, 2)
            events = conn.exec(select(orm.Event).order_by(orm.Event.id)).all()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].type, "connect")

            # Second cycle: traffic increases; peer 1 still online, no new events.
            res = app.scrape_once(
                conn,
                self.now + 20,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 150, 300, self.now - 10, self.now + 15), "error": None}],
                clients,
                online_window=300,
            )
            snap = conn.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
            self.assertEqual(snap.rx_delta, 50)  # upload (server rx)
            self.assertEqual(snap.tx_delta, 100)  # download (server tx)
            self.assertEqual(snap.dt, 20)
            self.assertEqual(snap.online, 2)
            events = conn.exec(select(orm.Event).order_by(orm.Event.id)).all()
            self.assertEqual(len(events), 2)
            self.assertEqual(events[1].type, "connect")
            self.assertEqual(events[1].allowed_ip, "10.8.1.2")

            # Peer 1 handshake ages out; peer 2 fresh.
            res = app.scrape_once(
                conn,
                self.now + 400,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 150, 300, self.now - 10, self.now + 395, 10, 20), "error": None}],
                clients,
                online_window=300,
            )
            self.assertEqual(res["online"], 1)
            types = [(e.type, e.allowed_ip) for e in conn.exec(select(orm.Event).order_by(orm.Event.id)).all()]
            self.assertIn(("disconnect", "10.8.1.1"), types)

            overview = app.build_overview(self.db_path, "1h", 300, "Test Server", ["amnezia-awg2"])
            self.assertEqual(overview["server"]["status"], 1)
            self.assertEqual(overview["summary"]["total_peers"], 2)
            self.assertEqual(overview["summary"]["online"], 1)
            self.assertEqual(len(overview["peers"]), 2)
            by_ip = {p["ip"]: p for p in overview["peers"]}
            self.assertEqual(by_ip["10.8.1.1"]["name"], "Phone")
            self.assertEqual(by_ip["10.8.1.1"]["name_source"], "clients.json")
            self.assertEqual(by_ip["10.8.1.2"]["name"], "Peer 10.8.1.2")
            self.assertEqual(by_ip["10.8.1.2"]["name_source"], "fallback")
            self.assertTrue(len(overview["series"]["timestamps"]) >= 1)
            self.assertTrue(len(overview["events"]) >= 3)

            metrics = app.build_metrics(self.db_path, 300, "Test Server")
            self.assertIn("awg_current_online{server=\"Test Server\"} 1", metrics)
            self.assertIn("awg_dau{", metrics)
            self.assertIn("awg_mau_abs{", metrics)
            self.assertIn('awg_peer_upload_bytes_total{peer="10.8.1.1",name="Phone",interface="awg0"} 150', metrics)
        finally:
            conn.close()

    def test_traffic_fallback_without_handshake(self) -> None:
        """AWG builds may return latest_handshake=0; traffic growth marks the peer online."""
        conn = app.connect(self.db_path)
        try:
            dump1 = "\n".join(
                [
                    interface_line("awg0"),
                    peer_line("awg0", self.key1, "198.51.100.1:40000", "10.8.1.1/32", 0, 100, 200),
                ]
            )
            res = app.scrape_once(
                conn, self.now, [{"container": "amnezia-awg2", "dump": dump1, "error": None}], []
            )
            self.assertEqual(res["online"], 0)
            self.assertEqual(res["active_24h"], 0)

            dump2 = "\n".join(
                [
                    interface_line("awg0"),
                    peer_line("awg0", self.key1, "198.51.100.1:40000", "10.8.1.1/32", 0, 150, 260),
                ]
            )
            res = app.scrape_once(
                conn, self.now + 20, [{"container": "amnezia-awg2", "dump": dump2, "error": None}], []
            )
            self.assertEqual(res["online"], 1)
            self.assertEqual(res["active_24h"], 1)
            self.assertEqual(res["active_30d"], 1)

            # After the online window with no more traffic the peer goes offline.
            res = app.scrape_once(
                conn, self.now + 500, [{"container": "amnezia-awg2", "dump": dump2, "error": None}], []
            )
            self.assertEqual(res["online"], 0)
            self.assertEqual(res["active_24h"], 1)

            events = conn.exec(select(orm.Event).order_by(orm.Event.id)).all()
            self.assertEqual([e.type for e in events], ["connect", "disconnect"])
        finally:
            conn.close()

    def test_scrape_uses_server_names_with_override_priority(self) -> None:
        server_clients = [
            {"name": "Phone Server", "public_key": self.key1, "allowed_ip": "10.8.1.1"},
            {"name": "Laptop Server", "public_key": "", "allowed_ip": "10.8.1.2"},
        ]
        override = [{"name": "Phone Override", "public_key": self.key1[:8], "allowed_ip": ""}]
        conn = app.connect(self.db_path)
        try:
            app.scrape_once(
                conn,
                self.now,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 10, 20, self.now, 0), "error": None}],
                override,
                server_clients=server_clients,
            )
            rows = {r.public_key: r for r in conn.exec(select(orm.Peer)).all()}
            self.assertEqual(rows[self.key1].alias, "Phone Override")
            self.assertEqual(rows[self.key1].name_source, "clients.json")
            self.assertEqual(rows[self.key2].alias, "Laptop Server")
            self.assertEqual(rows[self.key2].name_source, "amnezia")

            # Server names are used when clients.json has no override, and
            # renames in clientsTable are picked up on the next scrape.
            app.scrape_once(
                conn,
                self.now + 20,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 10, 20, self.now, 0), "error": None}],
                [],
                server_clients=server_clients,
            )
            overview = app.build_overview(self.db_path, "1h", 300, "Test", ["amnezia-awg2"])
            by_ip = {p["ip"]: p for p in overview["peers"]}
            self.assertEqual(by_ip["10.8.1.1"]["name"], "Phone Server")
            self.assertEqual(by_ip["10.8.1.1"]["name_source"], "amnezia")
            self.assertEqual(by_ip["10.8.1.2"]["name"], "Laptop Server")
            self.assertEqual(by_ip["10.8.1.2"]["name_source"], "amnezia")

            # No server names available: scraping still succeeds with fallback.
            app.scrape_once(
                conn,
                self.now + 40,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 10, 20, self.now, 0), "error": None}],
                [],
                server_clients=[],
            )
            overview = app.build_overview(self.db_path, "1h", 300, "Test", ["amnezia-awg2"])
            by_ip = {p["ip"]: p for p in overview["peers"]}
            self.assertEqual(by_ip["10.8.1.1"]["name"], "Peer 10.8.1.1")
            self.assertEqual(by_ip["10.8.1.1"]["name_source"], "fallback")
        finally:
            conn.close()

    def test_failure_keeps_last_values(self) -> None:
        conn = app.connect(self.db_path)
        try:
            app.scrape_once(
                conn,
                self.now,
                [{"container": "amnezia-awg2", "dump": self._dump(0, 1, 2, self.now, 0), "error": None}],
                [],
            )
            app.scrape_once(
                conn,
                self.now + 20,
                [{"container": "amnezia-awg2", "dump": None, "error": "container not found"}],
                [],
            )
            snap = conn.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
            self.assertEqual(snap.status, 0)
            self.assertEqual(snap.online, 1)
            self.assertIn("container not found", snap.error)
            overview = app.build_overview(self.db_path, "1h", 300, "Test", [])
            self.assertEqual(overview["server"]["status"], 0)
            self.assertEqual(overview["summary"]["online"], 1)
            self.assertIn("container not found", overview["server"]["error"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
