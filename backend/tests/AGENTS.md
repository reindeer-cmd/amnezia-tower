# Test agent instructions

## Before editing

1. Load the project first: read root [`../../AGENTS.md`](../../AGENTS.md),
   [`../../README.md`](../../README.md), [`../../docs/README.md`](../../docs/README.md),
   and the docs page for the feature being tested.
2. Inspect existing tests under `backend/tests/` and the code under test; follow
   the pytest fixture/helper style.

## Rules

- Use **pytest** (plus FastAPI `TestClient`/httpx), managed by **Poetry**
  (`package-mode = false`; dependencies in `pyproject.toml`/`poetry.lock`).
- Run from the repository root through Poetry (or `make test`):
  ```bash
  poetry install
  poetry run pytest
  ```
- Tests must be hermetic by default: use pytest `tmp_path`/`TemporaryDirectory`
  SQLite databases initialized via
  `backend.infrastructure.orm.initialize_database()` or
  `create_app(settings=Settings(...), start_workers=False)`, and mock SSH/
  network/remote adapters. Never connect to real servers or use real
  credentials/tokens/private keys/IPs. The PostgreSQL integration test in
  `test_database_backends.py` is skipped unless `TOWER_TEST_POSTGRES_URL` points
  at a throwaway database (it resets tower tables).
- Use documentation placeholder hosts (`203.0.113.10`, `198.51.100.20`) and
  synthetic keys/names (`alice`, `test-user`, etc.).
- Test areas:
  - `test_api.py` — FastAPI routes, Pydantic validation, Basic auth, job locks/
    conflicts, DI container, logging env/path
  - `test_database_backends.py` — `DASHBOARD_DB_BACKEND` selection/URL building,
    Alembic migrations/legacy adoption, optional PostgreSQL round-trip test
  - `test_activity.py` — AWG activity parsing/scrape/overview/metrics
  - `test_management.py` — AWG/Xray/Cloudflare config helpers
  - `test_tower_features.py` — DB metadata/export/import validation, tracker
    history, enforcement policy/transforms
  - shared fixtures/helpers are in `conftest.py`
- Tests should not depend on Docker, systemd, SSH servers, or the network. If
  behavior involves SSH, test pure parsers/policy builders or monkeypatch the
  operation adapter/use case. Job tests should release blocking events in
  `finally` blocks so executor threads do not leak.
- Application data access uses the SQLModel ORM; tests should use ORM sessions
  or API helpers rather than adding raw SQL queries (schema inspection/drop and
  test cleanup DDL are the only exceptions).

## After every edit

- If test commands, coverage scope, fixtures, or behavior change, update the
  affected docs (`docs/README.md`, `docs/operations/deployment.md`, and the
  feature page) in the same change.
- Keep docs examples in sync with actual test commands (`poetry run pytest`) and
  test file names.
- Do not write runtime data, `.db` files, `__pycache__`, `.pytest_cache`, or
  secrets into Git; `.gitignore` covers them but keep the tree clean.
