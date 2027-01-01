"""FastAPI API, Pydantic validation, DI container, logging and job-lock tests."""
from __future__ import annotations

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.application import servers as app_server_use_cases
from backend.application import services as app_service_use_cases
from backend.domain.errors import AppError
from backend.domain.models import JobSpec, LockTarget
from backend.infrastructure.config import Settings
from backend.tests.conftest import wait_for_job


def _auth_header(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_health_and_openapi_are_available(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}

    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    data = schema.json()
    assert data["info"]["title"] == "Amnezia Tower"
    assert "/api/servers" in data["paths"]
    assert "/api/users" in data["paths"]


def test_basic_auth_protects_api_but_not_health(settings: Settings) -> None:
    settings.dashboard_password = "s3cret"
    app = create_app(settings=settings, start_workers=False)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/servers").status_code == 401
        assert client.get("/api/servers").json() == {"error": "authentication required"}
        assert client.get("/api/servers", headers=_auth_header("admin", "wrong")).status_code == 401
        ok = client.get("/api/servers", headers=_auth_header("admin", "s3cret"))
        assert ok.status_code == 200
        assert ok.json() == {"servers": []}


def test_pydantic_validation_errors_are_400_json(client: TestClient) -> None:
    bad_port = client.post(
        "/api/servers",
        json={
            "name": "Example",
            "ssh_host": "203.0.113.10",
            "ssh_user": "root",
            "ssh_password": "secret",
            "ssh_port": 70000,
        },
    )
    assert bad_port.status_code == 400
    assert "error" in bad_port.json()

    unknown_field = client.post(
        "/api/users",
        json={"name": "alice", "not_a_field": True},
    )
    assert unknown_field.status_code == 400
    assert "error" in unknown_field.json()


def test_create_server_runs_as_job_and_releases_lock(client: TestClient, monkeypatch) -> None:
    created = {
        "server": {"id": 7, "name": "Example", "ssh_host": "203.0.113.10"},
        "probe": {"ok": True},
    }
    monkeypatch.setattr(
        app_server_use_cases.ops,
        "create_server",
        lambda db_path, data: created,
    )
    response = client.post(
        "/api/servers",
        json={
            "name": "Example",
            "ssh_host": "203.0.113.10",
            "ssh_user": "root",
            "ssh_password": "secret",
        },
    )
    assert response.status_code == 202
    job = response.json()["job"]
    assert job["action"] == "create-server"
    assert job["target_type"] == "server"
    done = wait_for_job(client, job["id"])
    assert done["status"] == "success", done
    assert done["result"] == created
    assert done["locks"] == [{"target_type": "server", "target_key": "new"}]

    logs_resp = client.get(f"/api/jobs/{job['id']}/logs")
    assert logs_resp.status_code == 200
    logs = logs_resp.json()["logs"]
    messages = [entry["message"] for entry in logs]
    assert messages[0] == "Queued"
    assert any("authentication: password" in msg for msg in messages)
    assert any("Testing SSH connection" in msg for msg in messages)
    assert any("Server saved with id #7" in msg for msg in messages)
    assert messages[-1] == "Completed"
    assert all(entry["job_id"] == job["id"] for entry in logs)
    assert "secret" not in json.dumps(logs)

    # Lock rows are released when the job finishes.
    jobs = client.get("/api/jobs").json()["jobs"]
    assert any(j["id"] == job["id"] and j["status"] == "success" for j in jobs)
    assert not client.app.state.container.job_store().active_job("server", "new")


def test_create_server_with_local_key_auth_needs_no_password(client: TestClient, monkeypatch) -> None:
    captured: dict = {}

    def fake_create(db_path, data):
        captured.update(data)
        return {
            "server": {"id": 8, "name": data["name"], "ssh_auth": data["ssh_auth"]},
            "probe": {"ok": True},
        }

    monkeypatch.setattr(app_server_use_cases.ops, "create_server", fake_create)
    response = client.post(
        "/api/servers",
        json={
            "name": "Key Server",
            "ssh_host": "203.0.113.10",
            "ssh_user": "root",
            "ssh_auth": "key",
        },
    )
    assert response.status_code == 202
    done = wait_for_job(client, response.json()["job"]["id"])
    assert done["status"] == "success", done
    assert captured["ssh_auth"] == "key"
    assert captured["ssh_password"] == ""


def test_job_logs_capture_custom_steps_and_failure(app, client: TestClient) -> None:
    job_service = app.state.container.job_service()

    def failing_runner(ctx):
        ctx.log("custom detail", level="warn")
        ctx.update(50, "Halfway there")
        raise AppError("boom failure")

    submitted = job_service.submit(
        JobSpec(
            kind="server",
            action="failing-action",
            target_type="server",
            target_key="99",
            locks=[LockTarget(target_type="server", target_key="99")],
        ),
        failing_runner,
    )
    done = wait_for_job(client, submitted["id"])
    assert done["status"] == "failed"
    logs = client.get(f"/api/jobs/{submitted['id']}/logs").json()["logs"]
    assert [entry["level"] for entry in logs] == ["info", "info", "warn", "info", "error"]
    assert [entry["message"] for entry in logs] == [
        "Queued",
        "Starting…",
        "custom detail",
        "Halfway there",
        "boom failure",
    ]
    assert logs[2]["progress"] is None
    assert logs[3]["progress"] == 50
    assert client.get("/api/jobs/999999/logs").status_code == 404


def test_entity_locks_block_conflicts_and_show_locks(app, client: TestClient, monkeypatch) -> None:
    job_service = app.state.container.job_service()
    release = threading.Event()
    started = threading.Event()

    def blocker(ctx):
        started.set()
        ctx.update(10, "holding locks")
        release.wait(5)
        return {"ok": True}

    blocking_job = job_service.submit(
        JobSpec(
            kind="server",
            action="block-server",
            target_type="server",
            target_key="1",
            locks=[
                LockTarget(target_type="server", target_key="1"),
                LockTarget(target_type="service", target_key="1:awg"),
            ],
        ),
        blocker,
    )
    try:
        assert started.wait(2)
        probe = client.post("/api/servers/1/probe")
        assert probe.status_code == 409
        assert "busy" in probe.json()["error"]
        action = client.post("/api/servers/1/services/awg/start")
        assert action.status_code == 409
        config = client.patch("/api/servers/1/services/awg", json={})
        assert config.status_code == 409

        listed = client.get("/api/jobs").json()["jobs"]
        locked = next(j for j in listed if j["id"] == blocking_job["id"])
        assert {"target_type": "service", "target_key": "1:awg"} in locked["locks"]
    finally:
        release.set()
    finished = job_service.wait_for_job(blocking_job["id"], timeout=5)
    assert finished["status"] == "success"
    assert not job_service.store.active_job("server", "1")


def test_service_lock_only_blocks_service_entity(app, client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(app_server_use_cases.ops, "server_detail", lambda db, sid: {"server": {"id": sid}})
    job_service = app.state.container.job_service()
    release = threading.Event()
    started = threading.Event()

    def blocker(ctx):
        started.set()
        release.wait(5)
        return {"ok": True}

    blocking_job = job_service.submit(
        JobSpec(
            kind="service",
            action="hold-service",
            target_type="service",
            target_key="1:awg",
            locks=[LockTarget(target_type="service", target_key="1:awg")],
        ),
        blocker,
    )
    try:
        assert started.wait(2)
        action = client.post("/api/servers/1/services/awg/start")
        assert action.status_code == 409
        # The server itself is not locked by a service-only job.
        probe = client.post("/api/servers/1/probe")
        assert probe.status_code == 202
        wait_for_job(client, probe.json()["job"]["id"])
    finally:
        release.set()
    assert job_service.wait_for_job(blocking_job["id"])["status"] == "success"
    assert not job_service.store.active_job("service", "1:awg")


def test_service_logs_endpoint_is_fast_and_not_a_job(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        app_service_use_cases.ops,
        "service_logs",
        lambda db_path, server_id, service: {
            "ok": True,
            "service": service,
            "container": "amnezia-xray",
            "logs": "recent logs",
        },
    )
    before = len(client.get("/api/jobs").json()["jobs"])
    response = client.get("/api/servers/1/services/xray/logs")
    assert response.status_code == 200
    assert response.json()["logs"] == "recent logs"
    assert response.json()["container"] == "amnezia-xray"
    after = len(client.get("/api/jobs").json()["jobs"])
    assert after == before


def test_service_config_update_is_synchronous_and_locked(app, client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        app_service_use_cases.ops,
        "update_server_service",
        lambda db, sid, svc, data: {"saved": data},
    )
    monkeypatch.setattr(
        app_service_use_cases.ops,
        "get_server_services",
        lambda db, sid: {"services": {}},
    )
    response = client.patch("/api/servers/1/services/cloudflare", json={"enabled": True})
    assert response.status_code == 200
    assert response.json()["config"] == {"saved": {"enabled": True}}
    assert response.json()["service"] == "cloudflare"


def test_panel_user_crud_jobs_and_validation(client: TestClient) -> None:
    created = client.post("/api/users", json={"name": "alice", "assignments": []})
    assert created.status_code == 202
    body = created.json()
    assert body["user"]["name"] == "alice"
    wait_for_job(client, body["job"]["id"])

    duplicate = client.post("/api/users", json={"name": "alice"})
    assert duplicate.status_code == 409

    invalid_service = client.post(
        "/api/users",
        json={"name": "bob", "assignments": [{"server_id": 1, "services": ["bogus"]}]},
    )
    assert invalid_service.status_code == 400

    updated = client.patch(f"/api/users/{body['user']['id']}", json={"note": "updated"})
    assert updated.status_code == 202
    done = wait_for_job(client, updated.json()["job"]["id"])
    assert done["status"] == "success"
    assert updated.json()["user"]["note"] == "updated"

    deleted = client.delete(f"/api/users/{body['user']['id']}")
    assert deleted.status_code == 202
    del_done = wait_for_job(client, deleted.json()["job"]["id"])
    assert del_done["status"] == "success"
    assert client.get(f"/api/users/{body['user']['id']}").status_code == 404


def test_database_export_and_import_job(client: TestClient) -> None:
    export = client.get("/api/db/export")
    assert export.status_code == 200
    assert export.headers["content-type"] == "application/octet-stream"
    assert "amnezia-tower-v" in export.headers["content-disposition"]
    assert export.headers["x-tower-schema-version"] == "5"
    data = export.content

    rejected = client.post("/api/db/import", content=b"not sqlite")
    assert rejected.status_code == 400
    assert "not a SQLite database" in rejected.json()["error"]

    imported = client.post(
        "/api/db/import",
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert imported.status_code == 202
    job = imported.json()["job"]
    done = wait_for_job(client, job["id"], timeout=10)
    assert done["status"] == "success", done
    assert done["result"]["schema_version"] == 5
    logs = client.get(f"/api/jobs/{job['id']}/logs").json()["logs"]
    assert any(entry["message"] == "Completed" for entry in logs)

    info = client.get("/api/db").json()["database"]
    assert info["app_id"] == "amnezia-tower"
    assert info["schema_version"] == 5


def test_logging_writes_console_and_file_with_env_path(tmp_path: Path, monkeypatch) -> None:
    log_file = tmp_path / "logs" / "custom.log"
    monkeypatch.setenv("LOG_FILE", str(log_file))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "ignored"))
    monkeypatch.setenv("DASHBOARD_DB", str(tmp_path / "env.db"))
    monkeypatch.setenv("CLIENTS_FILE", str(tmp_path / "clients.json"))
    settings = Settings(_env_file=None)
    assert settings.resolved_log_file == log_file
    app = create_app(settings=settings, start_workers=False)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/db").status_code == 200
    text = log_file.read_text(encoding="utf-8")
    assert "Amnezia Tower starting" in text
    assert "GET /healthz" in text
    assert "GET /api/db" in text


def test_di_container_wires_singletons(app) -> None:
    container = app.state.container
    assert container.settings() is app.state.settings
    assert container.job_service() is container.job_service()
    assert container.job_store() is container.job_store()
    assert container.server_use_cases() is container.server_use_cases()


def test_concurrent_lock_claims_are_atomic(app) -> None:
    store = app.state.container.job_store()
    barrier = threading.Barrier(6)

    def claim(index: int) -> str:
        barrier.wait(2)
        try:
            store.claim_job(
                kind="server",
                action=f"race-{index}",
                target_type="server",
                target_key="9",
                locks=[("server", "9")],
            )
            return "claimed"
        except AppError as exc:
            assert exc.status == 409
            return "blocked"

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(claim, range(6)))
    assert results.count("claimed") == 1
    assert results.count("blocked") == 5
    assert store.active_job("server", "9") is not None
