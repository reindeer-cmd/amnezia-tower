"""Ported legacy tower feature tests (DB portability, tracker, enforcement)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine
from sqlmodel import select

from backend.domain import constants as tower_constants
from backend.domain.errors import ManagementError
from backend.infrastructure import (
    database as db_ops,
    enforcement,
    enforcer_runtime,
    orm,
    servers as server_ops,
    tracker,
)


def create_server(db_path: str, name: str = "Test Server") -> int:
    now = int(time.time())
    with orm.session_scope(db_path) as session:
        row = orm.Server(
            name=name, ssh_host="203.0.113.10", ssh_port=22, ssh_user="root",
            ssh_password="secret", created_at=now, updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return int(row.id)


def test_init_marks_tower_metadata(tower_db: str) -> None:
    info = db_ops.tower_info(tower_db)
    assert info["app_id"] == "amnezia-tower"
    assert info["schema_version"] == tower_constants.TOWER_SCHEMA_VERSION
    assert info["current_schema_version"] == 3
    assert info["compatible"] is True


def test_export_is_valid_tower_database_with_current_version(tower_db: str, tmp_path: Path) -> None:
    create_server(tower_db, "Exported Server")
    data, filename, version = db_ops.export_tower_db(tower_db)
    assert filename.startswith("amnezia-tower-v")
    assert version == tower_constants.TOWER_SCHEMA_VERSION
    out = tmp_path / "exported.db"
    out.write_bytes(data)
    valid = db_ops.validate_tower_db(str(out), require_current=True)
    assert valid["app_id"] == "amnezia-tower"
    with orm.session_scope(str(out)) as session:
        names = [r.name for r in session.exec(select(orm.Server)).all()]
    assert "Exported Server" in names


def test_import_rejects_foreign_sqlite(tmp_path: Path) -> None:
    foreign = tmp_path / "foreign.db"
    engine = create_engine(f"sqlite:///{foreign}")
    metadata = MetaData()
    Table("x", metadata, Column("id", Integer, primary_key=True))
    metadata.create_all(engine)
    engine.dispose()
    with pytest.raises(ManagementError) as exc_info:
        db_ops.validate_tower_db(str(foreign))
    assert "not an Amnezia Tower" in exc_info.value.message
    with pytest.raises(ManagementError):
        db_ops.save_import_candidate(foreign.read_bytes())


def test_import_rejects_lower_schema_version(tower_db: str, tmp_path: Path) -> None:
    data, _filename, _version = db_ops.export_tower_db(tower_db)
    lower = tmp_path / "lower.db"
    lower.write_bytes(data)
    with orm.session_scope(str(lower)) as session:
        row = session.get(orm.TowerMeta, "schema_version")
        assert row is not None
        row.value = "1"
        session.add(row)
        session.commit()
    with pytest.raises(ManagementError) as exc_info:
        db_ops.validate_tower_db(str(lower), require_current=True)
    assert exc_info.value.status == 409
    assert "lower" in exc_info.value.message

    target = str(tmp_path / "target.db")
    orm.initialize_database(target)
    create_server(target, "Original")
    with pytest.raises(ManagementError):
        db_ops.import_tower_db(str(lower), target)
    names = [s["name"] for s in server_ops.list_servers(target)]
    assert names == ["Original"]


def test_import_accepts_valid_tower_database_and_preserves_data(tower_db: str, tmp_path: Path) -> None:
    create_server(tower_db, "Imported Server")
    data, _filename, _version = db_ops.export_tower_db(tower_db)
    candidate = db_ops.save_import_candidate(data)
    target = str(tmp_path / "target.db")
    orm.initialize_database(target)
    create_server(target, "Old Server")
    try:
        result = db_ops.import_tower_db(candidate, target)
    finally:
        db_ops.cleanup_import_candidate(candidate)
    assert result["ok"] is True
    assert result["schema_version"] == tower_constants.TOWER_SCHEMA_VERSION
    names = [s["name"] for s in server_ops.list_servers(target)]
    assert names == ["Imported Server"]


def test_import_accepts_newer_schema_without_downgrading_version(tower_db: str, tmp_path: Path) -> None:
    data, _filename, _version = db_ops.export_tower_db(tower_db)
    newer = tmp_path / "newer.db"
    newer.write_bytes(data)
    with orm.session_scope(str(newer)) as session:
        row = session.get(orm.TowerMeta, "schema_version")
        assert row is not None
        row.value = str(tower_constants.TOWER_SCHEMA_VERSION + 5)
        session.add(row)
        session.commit()
    valid = db_ops.validate_tower_db(str(newer), require_current=True)
    assert valid["schema_version"] == tower_constants.TOWER_SCHEMA_VERSION + 5
    target = str(tmp_path / "target.db")
    orm.initialize_database(target)
    db_ops.import_tower_db(str(newer), target)
    assert db_ops.tower_info(target)["schema_version"] == tower_constants.TOWER_SCHEMA_VERSION + 5


def test_parse_collection_output() -> None:
    now = 1_800_000_000
    awg_dump = "\n".join(
        [
            "\t".join(["awg0", "priv", "pub", "37699"] + [str(i) for i in range(1, 27)]),
            "\t".join(["awg0", "PEER1", "psk", "203.0.113.5:51820", "10.8.1.2/32", str(now - 30), "100", "200", "25"]),
            "\t".join(["awg0", "PEER2", "psk", "(none)", "10.8.1.3/32", "0", "50", "60", "0"]),
        ]
    )
    xray_json = json.dumps({"inbounds": [{"protocol": "vless", "settings": {"clients": [{"id": "uuid1"}, {"id": "uuid2"}]}}]})
    out = "\n".join(
        [
            "::HOSTNAME::", "vps-1",
            "::OS::", "AlmaLinux 10",
            "::UPTIME::", "172800.5",
            "::LOAD::", "0.25 0.50 0.75 1/100 1234",
            "::NPROC::", "4",
            "::MEMINFO::", "MemTotal:       2048000 kB", "MemAvailable:    512000 kB",
            "::DISK::", "/dev/vda1 10485760 5242880 5242880 50% /",
            "::NET::", "Inter-| Receive | Transmit", " face |bytes packets|bytes packets",
            "  eth0: 1000 1 0 0 0 0 0 0 2000 1 0 0 0 0 0 0",
            "    lo: 9999 1 0 0 0 0 0 0 9999 1 0 0 0 0 0 0",
            "::DOCKER::", "amnezia-awg2\tUp 2 hours", "amnezia-xray\tUp 2 hours (healthy)",
            "::AWGDUMP::", awg_dump,
            "::XRAY::", xray_json,
            "::ENFORCER::", json.dumps({"users": {"1": {"active": True}}}),
            "::END::",
        ]
    )
    server = {"container": "amnezia-awg2", "xray_container": "amnezia-xray"}
    metrics = tracker._parse_collection_output(out, server, now)
    assert metrics["hostname"] == "vps-1"
    assert metrics["cpu_count"] == 4
    assert metrics["mem_total"] == 2048000 * 1024
    assert metrics["mem_used"] == (2048000 - 512000) * 1024
    assert metrics["disk_used"] == 5242880 * 1024
    assert metrics["net_rx"] == 1000
    assert metrics["net_tx"] == 2000
    assert metrics["docker_running"] == 2
    assert metrics["awg_peers"] == 2
    assert metrics["awg_online"] == 1
    assert (metrics["awg_rx"], metrics["awg_tx"]) == (150, 260)
    assert metrics["xray_clients"] == 2
    services = json.loads(metrics["services_json"])
    assert services["awg"]["running"]
    assert services["xray"]["running"]
    assert not services["dns"]["exists"]


def test_record_and_query_history(tower_db: str) -> None:
    sid = create_server(tower_db)
    now = int(time.time())
    metrics = {
        "reachable": 1, "latency_ms": 12.5, "hostname": "vps", "os_name": "Linux",
        "uptime_s": 1000, "load1": 0.4, "load5": 0.3, "load15": 0.2, "cpu_count": 2,
        "mem_total": 1000, "mem_used": 400, "disk_total": 2000, "disk_used": 500,
        "net_rx": 10, "net_tx": 20, "docker_running": 1, "docker_total": 2,
        "awg_peers": 3, "awg_online": 1, "awg_rx": 100, "awg_tx": 200,
        "xray_clients": 2, "services_json": "{}", "enforcer_json": "{}", "error": None,
    }
    tracker.record_sample(tower_db, sid, metrics, ts=now - 600)
    metrics2 = dict(metrics, load1=0.9, reachable=1)
    tracker.record_sample(tower_db, sid, metrics2, ts=now)
    hist = tracker.get_server_history(tower_db, sid, "24h")
    assert hist["sample_count"] == 2
    assert hist["latest"]["load1"] == 0.9
    assert len(hist["series"]) == 2
    servers = server_ops.list_servers(tower_db)
    assert servers[0]["tracker_reachable"] == 1
    assert servers[0]["last_seen"] == now
    with pytest.raises(ManagementError):
        tracker.get_server_history(tower_db, sid, "bad-range")


def test_policy_build_includes_credentials_and_limits(tower_db: str) -> None:
    sid = create_server(tower_db)
    now = int(time.time())
    with orm.session_scope(tower_db) as session:
        user = orm.PanelUser(
            name="alice", enabled=1, expires_at=now + 3600,
            data_limit_bytes=1073741824, speed_limit_kbps=5000,
            created_at=now, updated_at=now,
        )
        session.add(user)
        session.flush()
        uid = int(user.id)
        session.add(orm.PanelUserService(
            user_id=uid, server_id=sid, service="awg",
            credential_json=json.dumps({"active": True, "client_id": "PUB1", "allowed_ip": "10.8.1.2"}),
            created_at=now, updated_at=now,
        ))
        session.add(orm.ManagedClient(
            server_id=sid, client_id="PUB1", name="alice", allowed_ip="10.8.1.2",
            private_key="priv", psk="PSK1", created_at=now,
        ))
        session.commit()
    policy = enforcement.build_server_policy(tower_db, sid)
    assert policy["app_id"] == "amnezia-tower"
    assert len(policy["users"]) == 1
    user_policy = policy["users"][0]
    assert user_policy["name"] == "alice"
    assert user_policy["enabled"] is True
    assert user_policy["data_limit_bytes"] == 1073741824
    awg_policy = user_policy["services"]["awg"]
    assert awg_policy["psk"] == "PSK1"
    assert awg_policy["allowed_ip"] == "10.8.1.2"
    assert awg_policy["client_id"] == "PUB1"


def test_enforcer_runtime_compiles() -> None:
    compile(enforcement.get_local_runtime_source(), "user-enforcer.py", "exec")


def test_remote_install_script_contains_policy_and_units() -> None:
    policy = {"app_id": "amnezia-tower", "server_id": 1, "users": []}
    script = enforcement._remote_install_script(policy, "print('ok')")
    assert "amnezia-tower-enforcer.timer" in script
    assert "users.json" in script
    assert "/opt/amnezia-tower/user-enforcer.py" in script


def test_awg_config_peer_roundtrip() -> None:
    base = "[Interface]\nPrivateKey = secret\nListenPort = 37699\n"
    cfg, changed = enforcer_runtime.awg_ensure_peer(base, "PEER1", "PSK1", "10.8.1.2")
    assert changed is True
    assert "PublicKey = PEER1" in cfg
    assert "PresharedKey = PSK1" in cfg
    assert "AllowedIPs = 10.8.1.2/32" in cfg
    cfg2, changed2 = enforcer_runtime.awg_ensure_peer(cfg, "PEER1", "PSK1", "10.8.1.2")
    assert changed2 is False
    assert cfg == cfg2
    cfg3, removed = enforcer_runtime.awg_remove_peer(cfg, "PEER1")
    assert removed is True
    assert "PEER1" not in cfg3
    assert "PrivateKey = secret" in cfg3


def test_awg_clients_table_roundtrip() -> None:
    table = json.dumps([{"clientId": "OTHER", "userData": {"clientName": "other"}}])
    table2, changed = enforcer_runtime.clients_table_ensure(table, "PEER1", "alice", "10.8.1.2/32")
    assert changed is True
    parsed = json.loads(table2)
    assert {x["clientId"] for x in parsed} == {"OTHER", "PEER1"}
    table3, removed = enforcer_runtime.clients_table_remove(table2, "PEER1")
    assert removed is True
    assert [x["clientId"] for x in json.loads(table3)] == ["OTHER"]


def test_xray_client_roundtrip() -> None:
    cfg = {"inbounds": [{"protocol": "vless", "streamSettings": {"security": "reality"}, "settings": {"clients": [{"id": "existing", "flow": "xtls-rprx-vision"}]}}]}
    table = json.dumps([{"clientId": "existing", "userData": {"clientName": "old"}}])
    cfg2, table2, changed = enforcer_runtime.xray_ensure_client(cfg, table, "new-uuid", "newuser")
    assert changed is True
    clients = cfg2["inbounds"][0]["settings"]["clients"]
    assert [c["id"] for c in clients] == ["existing", "new-uuid"]
    assert clients[1]["flow"] == "xtls-rprx-vision"
    cfg3, table3, removed = enforcer_runtime.xray_remove_client(cfg2, table2, "new-uuid")
    assert removed is True
    assert [c["id"] for c in cfg3["inbounds"][0]["settings"]["clients"]] == ["existing"]
    assert [x["clientId"] for x in json.loads(table3)] == ["existing"]


def test_block_rules_and_usage_rollover() -> None:
    now = 1_800_000_000
    assert enforcer_runtime.evaluate_block({"enabled": 0}, 0, now) == "disabled"
    assert enforcer_runtime.evaluate_block({"enabled": 1, "expires_at": now - 1}, 0, now) == "expired"
    assert enforcer_runtime.evaluate_block({"enabled": 1, "data_limit_bytes": 100}, 100, now) == "data_limit"
    assert enforcer_runtime.evaluate_block({"enabled": 1, "data_limit_bytes": 100}, 99, now) is None
    dump = "\n".join(
        [
            "\t".join(["awg0", "priv", "pub", "37699"] + [str(i) for i in range(1, 27)]),
            "\t".join(["awg0", "PEER1", "psk", "ep", "10.8.1.2/32", "0", "40", "60", "0"]),
        ]
    )
    assert enforcer_runtime.awg_usage_for_client(dump, "PEER1") == 100
