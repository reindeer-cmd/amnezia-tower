"""Backend activity tests (parsing, scraping, overview, metrics)."""
from __future__ import annotations

import json
import shlex
import struct
from pathlib import Path

import pytest
from sqlmodel import select

from backend.infrastructure import activity, orm
from backend.infrastructure.config import Settings


def interface_line(iface: str = "awg0", port: int = 37699) -> str:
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


KEY1 = "KEYONEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
KEY2 = "KEYTWOBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB="
NOW = 1_700_000_000


def make_dump(t1: int, rx1: int, tx1: int, hs1: int, hs2: int, rx2: int = 0, tx2: int = 0) -> str:
    return "\n".join(
        [
            interface_line(),
            peer_line("awg0", KEY1, "198.51.100.1:40000", "10.8.1.1/32", hs1, rx1, tx1),
            peer_line("awg0", KEY2, "(none)", "10.8.1.2/32", hs2, rx2, tx2),
        ]
    )


def test_parse_dump() -> None:
    now = 1_700_000_000
    text = "\n".join(
        [
            interface_line(),
            peer_line("awg0", "PEERKEYAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", "203.0.113.5:51820", "10.8.1.1/32", now - 10, 1000, 2000),
            peer_line("awg0", "PEERKEYBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=", "(none)", "10.8.1.2/32", 0, 0, 0),
        ]
    )
    parsed = activity.parse_awg_dump(text)
    assert len(parsed["interfaces"]) == 1
    assert parsed["interfaces"][0]["listen_port"] == 37699
    assert len(parsed["peers"]) == 2
    p1 = parsed["peers"][0]
    assert p1["interface"] == "awg0"
    assert p1["endpoint"] == "203.0.113.5:51820"
    assert p1["allowed_ip"] == "10.8.1.1"
    assert p1["latest_handshake"] == now - 10
    assert (p1["rx"], p1["tx"]) == (1000, 2000)
    p2 = parsed["peers"][1]
    assert p2["endpoint"] is None
    assert p2["latest_handshake"] == 0


def test_demux_docker_stream() -> None:
    def frame(stream: int, payload: bytes) -> bytes:
        return bytes([stream, 0, 0, 0]) + struct.pack(">I", len(payload)) + payload

    data = frame(1, b"hello ") + frame(1, b"world\n") + frame(2, b"")
    assert activity.demux_docker_stream(data) == "hello world\n"
    assert activity.demux_docker_stream(b"plain output") == "plain output"


def test_resolve_alias() -> None:
    clients = [
        {"name": "Phone", "public_key": "ABCDEFGH1234", "allowed_ip": ""},
        {"name": "Laptop", "public_key": "", "allowed_ip": "10.8.1.2"},
    ]
    assert activity.resolve_alias("ABCDEFGH1234xyz", "10.8.1.9", clients) == "Phone"
    assert activity.resolve_alias("OTHERKEY", "10.8.1.2", clients) == "Laptop"
    assert activity.resolve_alias("OTHERKEY", "10.8.1.3", clients) is None


def test_parse_clients_table() -> None:
    raw = json.dumps(
        [
            {
                "clientId": "FULLPUBLICKEYONE",
                "userData": {"clientName": "Phone", "allowed_ips": "10.8.1.1/32"},
            },
            {"clientId": "FULLPUBLICKEYTWO", "userData": {"clientName": "Laptop"}},
            {"clientId": "EMPTY", "userData": {"clientName": "  "}},
        ]
    )
    assert activity.parse_clients_table(raw) == [
        {"name": "Phone", "public_key": "FULLPUBLICKEYONE", "allowed_ip": "10.8.1.1"},
        {"name": "Laptop", "public_key": "FULLPUBLICKEYTWO", "allowed_ip": None},
    ]
    object_format = activity.parse_clients_table(json.dumps({"OLDKEY": {"clientName": "Old Format User"}}))
    assert object_format == [{"name": "Old Format User", "public_key": "OLDKEY", "allowed_ip": None}]
    assert activity.parse_clients_table("not json") == []


def test_container_clients_path() -> None:
    assert activity.container_clients_path("amnezia-awg2") == "/opt/amnezia/awg/clientsTable"
    assert activity.container_clients_path("amnezia-awg") == "/opt/amnezia/awg/clientsTable"
    assert activity.container_clients_path("amnezia-xray") == "/opt/amnezia/xray/clientsTable"


def test_resolve_peer_name_priority() -> None:
    override = [{"name": "Override", "public_key": "", "allowed_ip": "10.8.1.1"}]
    server = [{"name": "Server Name", "public_key": "FULLPUBLICKEY", "allowed_ip": "10.8.1.1"}]
    assert activity.resolve_peer_name("FULLPUBLICKEY", "10.8.1.1", override, server) == ("Override", "clients.json")
    assert activity.resolve_peer_name("FULLPUBLICKEY", "10.8.1.1", [], server) == ("Server Name", "amnezia")
    assert activity.resolve_peer_name("OTHERKEY", "10.8.1.9", [], server) == (None, "fallback")


def test_collect_server_clients_command(monkeypatch, tmp_path: Path) -> None:
    table_path = tmp_path / "clientsTable"
    table_path.write_text(json.dumps([{"clientId": "KEY1", "userData": {"clientName": "Alice"}}]), encoding="utf-8")
    monkeypatch.setenv("AWG_CLIENTS_COMMAND", "cat " + shlex.quote(str(table_path)))
    monkeypatch.setenv("CLIENTS_FILE", str(tmp_path / "clients.json"))
    def make_settings() -> Settings:
        return Settings(
            _env_file=None,
            dashboard_db=str(tmp_path / "tower.db"),
            log_dir=str(tmp_path / "logs"),
            clients_file=str(tmp_path / "clients.json"),
        )

    cfg = make_settings()
    assert activity.collect_server_clients(cfg) == [{"name": "Alice", "public_key": "KEY1", "allowed_ip": None}]

    monkeypatch.setenv("AWG_CLIENTS_COMMAND", "false")
    assert activity.collect_server_clients(make_settings()) == []

    missing = "cat " + shlex.quote(str(tmp_path / "missing"))
    monkeypatch.setenv("AWG_CLIENTS_COMMAND", missing)
    assert activity.collect_server_clients(make_settings()) == []


def test_scrape_lifecycle(tower_db: str) -> None:
    clients = [{"name": "Phone", "public_key": "KEYONEAA", "allowed_ip": ""}]
    session = activity.connect(tower_db)
    try:
        res = activity.scrape_once(
            session,
            NOW,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 100, 200, NOW - 10, 0), "error": None}],
            clients,
            online_window=300,
            retention_days=30,
        )
        assert res["status"] == 1
        assert res["online"] == 1
        assert res["active_24h"] == 1
        assert res["active_30d"] == 1
        assert res["total_peers"] == 2

        snap = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
        assert snap is not None
        assert snap.online == 1
        assert snap.total_peers == 2
        events = session.exec(select(orm.Event).order_by(orm.Event.id)).all()
        assert len(events) == 1
        assert events[0].type == "connect"

        # Second cycle: traffic increases; peer 1 still online, no new events.
        res = activity.scrape_once(
            session,
            NOW + 20,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 150, 300, NOW - 10, NOW + 15), "error": None}],
            clients,
            online_window=300,
        )
        snap = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
        assert snap is not None
        assert snap.rx_delta == 50  # upload (server rx)
        assert snap.tx_delta == 100  # download (server tx)
        assert snap.dt == 20
        assert snap.online == 2
        events = session.exec(select(orm.Event).order_by(orm.Event.id)).all()
        assert len(events) == 2
        assert events[1].type == "connect"
        assert events[1].allowed_ip == "10.8.1.2"

        # Peer 1 handshake ages out; peer 2 fresh.
        res = activity.scrape_once(
            session,
            NOW + 400,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 150, 300, NOW - 10, NOW + 395, 10, 20), "error": None}],
            clients,
            online_window=300,
        )
        assert res["online"] == 1
        types = [(e.type, e.allowed_ip) for e in session.exec(select(orm.Event).order_by(orm.Event.id)).all()]
        assert ("disconnect", "10.8.1.1") in types

        overview = activity.build_overview(tower_db, "1h", 300, "Test Server", ["amnezia-awg2"])
        assert overview["server"]["status"] == 1
        assert overview["summary"]["total_peers"] == 2
        assert overview["summary"]["online"] == 1
        assert len(overview["peers"]) == 2
        by_ip = {p["ip"]: p for p in overview["peers"]}
        assert by_ip["10.8.1.1"]["name"] == "Phone"
        assert by_ip["10.8.1.1"]["name_source"] == "clients.json"
        assert by_ip["10.8.1.2"]["name"] == "Peer 10.8.1.2"
        assert by_ip["10.8.1.2"]["name_source"] == "fallback"
        assert len(overview["series"]["timestamps"]) >= 1
        assert len(overview["events"]) >= 3

        metrics = activity.build_metrics(tower_db, 300, "Test Server")
        assert 'awg_current_online{server="Test Server"} 1' in metrics
        assert "awg_dau{" in metrics
        assert "awg_mau_abs{" in metrics
        assert 'awg_peer_upload_bytes_total{peer="10.8.1.1",name="Phone",interface="awg0"} 150' in metrics
    finally:
        session.close()


def test_traffic_fallback_without_handshake(tower_db: str) -> None:
    """AWG builds may return latest_handshake=0; traffic growth marks the peer online."""
    session = activity.connect(tower_db)
    try:
        dump1 = "\n".join(
            [interface_line(), peer_line("awg0", KEY1, "198.51.100.1:40000", "10.8.1.1/32", 0, 100, 200)]
        )
        res = activity.scrape_once(session, NOW, [{"container": "amnezia-awg2", "dump": dump1, "error": None}], [])
        assert res["online"] == 0
        assert res["active_24h"] == 0

        dump2 = "\n".join(
            [interface_line(), peer_line("awg0", KEY1, "198.51.100.1:40000", "10.8.1.1/32", 0, 150, 260)]
        )
        res = activity.scrape_once(session, NOW + 20, [{"container": "amnezia-awg2", "dump": dump2, "error": None}], [])
        assert res["online"] == 1
        assert res["active_24h"] == 1
        assert res["active_30d"] == 1

        res = activity.scrape_once(session, NOW + 500, [{"container": "amnezia-awg2", "dump": dump2, "error": None}], [])
        assert res["online"] == 0
        assert res["active_24h"] == 1

        events = session.exec(select(orm.Event).order_by(orm.Event.id)).all()
        assert [e.type for e in events] == ["connect", "disconnect"]
    finally:
        session.close()


def test_scrape_uses_server_names_with_override_priority(tower_db: str) -> None:
    server_clients = [
        {"name": "Phone Server", "public_key": KEY1, "allowed_ip": "10.8.1.1"},
        {"name": "Laptop Server", "public_key": "", "allowed_ip": "10.8.1.2"},
    ]
    override = [{"name": "Phone Override", "public_key": KEY1[:8], "allowed_ip": ""}]
    session = activity.connect(tower_db)
    try:
        activity.scrape_once(
            session,
            NOW,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 10, 20, NOW, 0), "error": None}],
            override,
            server_clients=server_clients,
        )
        rows = {r.public_key: r for r in session.exec(select(orm.Peer)).all()}
        assert rows[KEY1].alias == "Phone Override"
        assert rows[KEY1].name_source == "clients.json"
        assert rows[KEY2].alias == "Laptop Server"
        assert rows[KEY2].name_source == "amnezia"

        activity.scrape_once(
            session,
            NOW + 20,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 10, 20, NOW, 0), "error": None}],
            [],
            server_clients=server_clients,
        )
        overview = activity.build_overview(tower_db, "1h", 300, "Test", ["amnezia-awg2"])
        by_ip = {p["ip"]: p for p in overview["peers"]}
        assert by_ip["10.8.1.1"]["name"] == "Phone Server"
        assert by_ip["10.8.1.1"]["name_source"] == "amnezia"
        assert by_ip["10.8.1.2"]["name"] == "Laptop Server"
        assert by_ip["10.8.1.2"]["name_source"] == "amnezia"

        activity.scrape_once(
            session,
            NOW + 40,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 10, 20, NOW, 0), "error": None}],
            [],
            server_clients=[],
        )
        overview = activity.build_overview(tower_db, "1h", 300, "Test", ["amnezia-awg2"])
        by_ip = {p["ip"]: p for p in overview["peers"]}
        assert by_ip["10.8.1.1"]["name"] == "Peer 10.8.1.1"
        assert by_ip["10.8.1.1"]["name_source"] == "fallback"
    finally:
        session.close()


def test_failure_keeps_last_values(tower_db: str) -> None:
    session = activity.connect(tower_db)
    try:
        activity.scrape_once(
            session,
            NOW,
            [{"container": "amnezia-awg2", "dump": make_dump(0, 1, 2, NOW, 0), "error": None}],
            [],
        )
        activity.scrape_once(
            session,
            NOW + 20,
            [{"container": "amnezia-awg2", "dump": None, "error": "container not found"}],
            [],
        )
        snap = session.exec(select(orm.Snapshot).order_by(orm.Snapshot.ts.desc()).limit(1)).first()
        assert snap is not None
        assert snap.status == 0
        assert snap.online == 1
        assert "container not found" in (snap.error or "")
        overview = activity.build_overview(tower_db, "1h", 300, "Test", [])
        assert overview["server"]["status"] == 0
        assert overview["summary"]["online"] == 1
        assert "container not found" in overview["server"]["error"]
    finally:
        session.close()
