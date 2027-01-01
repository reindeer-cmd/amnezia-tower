#!/usr/bin/env python3
"""Tests for tower DB export/import, per-server history and offline policy."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.domain import constants as tower_constants  # noqa: E402
from backend.domain.errors import ManagementError  # noqa: E402
from backend.infrastructure import (  # noqa: E402
    activity as app,
    database as db_ops,
    enforcement,
    enforcer_runtime,
    orm,
    servers as server_ops,
    tracker,
)


def _create_server(db_path: str, name: str = "Test Server") -> int:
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


class DatabasePortabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "tower.db")
        app.init_db(self.db)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_init_marks_tower_metadata(self) -> None:
        info = db_ops.tower_info(self.db)
        self.assertEqual(info["app_id"], "amnezia-tower")
        self.assertEqual(info["schema_version"], tower_constants.TOWER_SCHEMA_VERSION)
        self.assertTrue(info["compatible"])

    def test_export_is_valid_tower_database_with_current_version(self) -> None:
        _create_server(self.db, "Exported Server")
        data, filename, version = db_ops.export_tower_db(self.db)
        self.assertTrue(filename.startswith("amnezia-tower-v"))
        self.assertEqual(version, tower_constants.TOWER_SCHEMA_VERSION)
        out = os.path.join(self.tmp.name, "exported.db")
        with open(out, "wb") as fh:
            fh.write(data)
        valid = db_ops.validate_tower_db(out, require_current=True)
        self.assertEqual(valid["app_id"], "amnezia-tower")
        with orm.session_scope(out) as session:
            from sqlmodel import select
            names = [r.name for r in session.exec(select(orm.Server)).all()]
        self.assertIn("Exported Server", names)

    def test_import_rejects_foreign_sqlite(self) -> None:
        foreign = os.path.join(self.tmp.name, "foreign.db")
        from sqlalchemy import Column, Integer, MetaData, Table, create_engine
        eng = create_engine(f"sqlite:///{foreign}")
        metadata = MetaData()
        Table("x", metadata, Column("id", Integer, primary_key=True))
        metadata.create_all(eng)
        eng.dispose()
        with self.assertRaises(ManagementError) as ctx:
            db_ops.validate_tower_db(foreign)
        self.assertIn("not an Amnezia Tower", ctx.exception.message)
        with open(foreign, "rb") as fh:
            with self.assertRaises(ManagementError):
                db_ops.save_import_candidate(fh.read())

    def test_import_rejects_lower_schema_version(self) -> None:
        data, _filename, _version = db_ops.export_tower_db(self.db)
        lower = os.path.join(self.tmp.name, "lower.db")
        with open(lower, "wb") as fh:
            fh.write(data)
        with orm.session_scope(lower) as session:
            row = session.get(orm.TowerMeta, "schema_version")
            assert row is not None
            row.value = "1"
            session.add(row)
            session.commit()
        with self.assertRaises(ManagementError) as ctx:
            db_ops.validate_tower_db(lower, require_current=True)
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("lower", ctx.exception.message)

        target = os.path.join(self.tmp.name, "target.db")
        app.init_db(target)
        _create_server(target, "Original")
        with self.assertRaises(ManagementError):
            db_ops.import_tower_db(lower, target)
        names = [s["name"] for s in server_ops.list_servers(target)]
        self.assertEqual(names, ["Original"])

    def test_import_accepts_valid_tower_database_and_preserves_data(self) -> None:
        _create_server(self.db, "Imported Server")
        data, _filename, _version = db_ops.export_tower_db(self.db)
        candidate = db_ops.save_import_candidate(data)
        target = os.path.join(self.tmp.name, "target.db")
        app.init_db(target)
        _create_server(target, "Old Server")
        try:
            result = db_ops.import_tower_db(candidate, target)
        finally:
            db_ops.cleanup_import_candidate(candidate)
        self.assertTrue(result["ok"])
        self.assertEqual(result["schema_version"], tower_constants.TOWER_SCHEMA_VERSION)
        names = [s["name"] for s in server_ops.list_servers(target)]
        self.assertEqual(names, ["Imported Server"])

    def test_import_accepts_newer_schema_without_downgrading_version(self) -> None:
        data, _filename, _version = db_ops.export_tower_db(self.db)
        newer = os.path.join(self.tmp.name, "newer.db")
        with open(newer, "wb") as fh:
            fh.write(data)
        with orm.session_scope(newer) as session:
            row = session.get(orm.TowerMeta, "schema_version")
            assert row is not None
            row.value = str(tower_constants.TOWER_SCHEMA_VERSION + 5)
            session.add(row)
            session.commit()
        valid = db_ops.validate_tower_db(newer, require_current=True)
        self.assertEqual(valid["schema_version"], tower_constants.TOWER_SCHEMA_VERSION + 5)
        target = os.path.join(self.tmp.name, "target.db")
        app.init_db(target)
        db_ops.import_tower_db(newer, target)
        self.assertEqual(
            db_ops.tower_info(target)["schema_version"],
            tower_constants.TOWER_SCHEMA_VERSION + 5,
        )


class TrackerTests(unittest.TestCase):
    def test_parse_collection_output(self) -> None:
        now = 1_800_000_000
        awg_dump = "\n".join([
            "\t".join(["awg0", "priv", "pub", "37699"] + [str(i) for i in range(1, 27)]),
            "\t".join(["awg0", "PEER1", "psk", "203.0.113.5:51820", "10.8.1.2/32", str(now - 30), "100", "200", "25"]),
            "\t".join(["awg0", "PEER2", "psk", "(none)", "10.8.1.3/32", "0", "50", "60", "0"]),
        ])
        xray_json = json.dumps({"inbounds": [{"protocol": "vless", "settings": {"clients": [{"id": "uuid1"}, {"id": "uuid2"}]}}]})
        out = "\n".join([
            "::HOSTNAME::", "vps-1",
            "::OS::", "AlmaLinux 10",
            "::UPTIME::", "172800.5",
            "::LOAD::", "0.25 0.50 0.75 1/100 1234",
            "::NPROC::", "4",
            "::MEMINFO::", "MemTotal:       2048000 kB", "MemAvailable:    512000 kB",
            "::DISK::", "/dev/vda1 10485760 5242880 5242880 50% /",
            "::NET::", "Inter-| Receive | Transmit", " face |bytes packets|bytes packets", "  eth0: 1000 1 0 0 0 0 0 0 2000 1 0 0 0 0 0 0", "    lo: 9999 1 0 0 0 0 0 0 9999 1 0 0 0 0 0 0",
            "::DOCKER::", "amnezia-awg2\tUp 2 hours", "amnezia-xray\tUp 2 hours (healthy)",
            "::AWGDUMP::", awg_dump,
            "::XRAY::", xray_json,
            "::ENFORCER::", json.dumps({"users": {"1": {"active": True}}}),
            "::END::",
        ])
        server = {"container": "amnezia-awg2", "xray_container": "amnezia-xray"}
        metrics = tracker._parse_collection_output(out, server, now)
        self.assertEqual(metrics["hostname"], "vps-1")
        self.assertEqual(metrics["cpu_count"], 4)
        self.assertEqual(metrics["mem_total"], 2048000 * 1024)
        self.assertEqual(metrics["mem_used"], (2048000 - 512000) * 1024)
        self.assertEqual(metrics["disk_used"], 5242880 * 1024)
        self.assertEqual(metrics["net_rx"], 1000)
        self.assertEqual(metrics["net_tx"], 2000)
        self.assertEqual(metrics["docker_running"], 2)
        self.assertEqual(metrics["awg_peers"], 2)
        self.assertEqual(metrics["awg_online"], 1)
        self.assertEqual((metrics["awg_rx"], metrics["awg_tx"]), (150, 260))
        self.assertEqual(metrics["xray_clients"], 2)
        services = json.loads(metrics["services_json"])
        self.assertTrue(services["awg"]["running"])
        self.assertTrue(services["xray"]["running"])
        self.assertFalse(services["dns"]["exists"])

    def test_record_and_query_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "tower.db")
            app.init_db(db)
            sid = _create_server(db)
            now = int(time.time())
            metrics = {
                "reachable": 1, "latency_ms": 12.5, "hostname": "vps", "os_name": "Linux",
                "uptime_s": 1000, "load1": 0.4, "load5": 0.3, "load15": 0.2, "cpu_count": 2,
                "mem_total": 1000, "mem_used": 400, "disk_total": 2000, "disk_used": 500,
                "net_rx": 10, "net_tx": 20, "docker_running": 1, "docker_total": 2,
                "awg_peers": 3, "awg_online": 1, "awg_rx": 100, "awg_tx": 200,
                "xray_clients": 2, "services_json": "{}", "enforcer_json": "{}", "error": None,
            }
            tracker.record_sample(db, sid, metrics, ts=now - 600)
            metrics2 = dict(metrics, load1=0.9, reachable=1)
            tracker.record_sample(db, sid, metrics2, ts=now)
            hist = tracker.get_server_history(db, sid, "24h")
            self.assertEqual(hist["sample_count"], 2)
            self.assertEqual(hist["latest"]["load1"], 0.9)
            self.assertEqual(len(hist["series"]), 2)
            servers = server_ops.list_servers(db)
            self.assertEqual(servers[0]["tracker_reachable"], 1)
            self.assertEqual(servers[0]["last_seen"], now)
            with self.assertRaises(ManagementError):
                tracker.get_server_history(db, sid, "bad-range")


class EnforcementTests(unittest.TestCase):
    def test_policy_build_includes_credentials_and_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "tower.db")
            app.init_db(db)
            sid = _create_server(db)
            now = int(time.time())
            with orm.session_scope(db) as session:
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
            policy = enforcement.build_server_policy(db, sid)
            self.assertEqual(policy["app_id"], "amnezia-tower")
            self.assertEqual(len(policy["users"]), 1)
            user = policy["users"][0]
            self.assertEqual(user["name"], "alice")
            self.assertTrue(user["enabled"])
            self.assertEqual(user["data_limit_bytes"], 1073741824)
            awg = user["services"]["awg"]
            self.assertEqual(awg["psk"], "PSK1")
            self.assertEqual(awg["allowed_ip"], "10.8.1.2")
            self.assertEqual(awg["client_id"], "PUB1")

    def test_enforcer_runtime_compiles(self) -> None:
        compile(enforcement.get_local_runtime_source(), "user-enforcer.py", "exec")

    def test_remote_install_script_contains_policy_and_units(self) -> None:
        policy = {"app_id": "amnezia-tower", "server_id": 1, "users": []}
        script = enforcement._remote_install_script(policy, "print('ok')")
        self.assertIn("amnezia-tower-enforcer.timer", script)
        self.assertIn("users.json", script)
        self.assertIn("/opt/amnezia-tower/user-enforcer.py", script)

    def test_awg_config_peer_roundtrip(self) -> None:
        base = "[Interface]\nPrivateKey = secret\nListenPort = 37699\n"
        cfg, changed = enforcer_runtime.awg_ensure_peer(base, "PEER1", "PSK1", "10.8.1.2")
        self.assertTrue(changed)
        self.assertIn("PublicKey = PEER1", cfg)
        self.assertIn("PresharedKey = PSK1", cfg)
        self.assertIn("AllowedIPs = 10.8.1.2/32", cfg)
        cfg2, changed2 = enforcer_runtime.awg_ensure_peer(cfg, "PEER1", "PSK1", "10.8.1.2")
        self.assertFalse(changed2)
        self.assertEqual(cfg, cfg2)
        cfg3, removed = enforcer_runtime.awg_remove_peer(cfg, "PEER1")
        self.assertTrue(removed)
        self.assertNotIn("PEER1", cfg3)
        self.assertIn("PrivateKey = secret", cfg3)

    def test_awg_clients_table_roundtrip(self) -> None:
        table = json.dumps([{"clientId": "OTHER", "userData": {"clientName": "other"}}])
        table2, changed = enforcer_runtime.clients_table_ensure(table, "PEER1", "alice", "10.8.1.2/32")
        self.assertTrue(changed)
        parsed = json.loads(table2)
        self.assertEqual({x["clientId"] for x in parsed}, {"OTHER", "PEER1"})
        table3, removed = enforcer_runtime.clients_table_remove(table2, "PEER1")
        self.assertTrue(removed)
        self.assertEqual([x["clientId"] for x in json.loads(table3)], ["OTHER"])

    def test_xray_client_roundtrip(self) -> None:
        cfg = {"inbounds": [{"protocol": "vless", "streamSettings": {"security": "reality"}, "settings": {"clients": [{"id": "existing", "flow": "xtls-rprx-vision"}]}}]}
        table = json.dumps([{"clientId": "existing", "userData": {"clientName": "old"}}])
        cfg2, table2, changed = enforcer_runtime.xray_ensure_client(cfg, table, "new-uuid", "newuser")
        self.assertTrue(changed)
        clients = cfg2["inbounds"][0]["settings"]["clients"]
        self.assertEqual([c["id"] for c in clients], ["existing", "new-uuid"])
        self.assertEqual(clients[1]["flow"], "xtls-rprx-vision")
        cfg3, table3, removed = enforcer_runtime.xray_remove_client(cfg2, table2, "new-uuid")
        self.assertTrue(removed)
        self.assertEqual([c["id"] for c in cfg3["inbounds"][0]["settings"]["clients"]], ["existing"])
        self.assertEqual([x["clientId"] for x in json.loads(table3)], ["existing"])

    def test_block_rules_and_usage_rollover(self) -> None:
        now = 1_800_000_000
        self.assertEqual(enforcer_runtime.evaluate_block({"enabled": 0}, 0, now), "disabled")
        self.assertEqual(enforcer_runtime.evaluate_block({"enabled": 1, "expires_at": now - 1}, 0, now), "expired")
        self.assertEqual(
            enforcer_runtime.evaluate_block({"enabled": 1, "data_limit_bytes": 100}, 100, now),
            "data_limit",
        )
        self.assertIsNone(enforcer_runtime.evaluate_block({"enabled": 1, "data_limit_bytes": 100}, 99, now))
        dump = "\n".join([
            "\t".join(["awg0", "priv", "pub", "37699"] + [str(i) for i in range(1, 27)]),
            "\t".join(["awg0", "PEER1", "psk", "ep", "10.8.1.2/32", "0", "40", "60", "0"]),
        ])
        self.assertEqual(enforcer_runtime.awg_usage_for_client(dump, "PEER1"), 100)


if __name__ == "__main__":
    unittest.main()
