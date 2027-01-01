# Test agent instructions

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), and the docs page for the feature
   being tested (`docs/architecture/`, `docs/operations/`, `docs/reference/`).
2. Inspect existing tests and the code under test; follow the pytest fixture /
   helper style.

## Rules

- Use **pytest** (plus FastAPI `TestClient`/httpx). Install `requirements-dev.txt`
  into your own untracked virtual environment; do not commit the venv.
- Run from your own local Python virtual environment:
  ```bash
  python -m pytest
  ```
- Tests must be hermetic: use pytest `tmp_path`/`TemporaryDirectory` SQLite
  databases initialized via `backend.infrastructure.orm.initialize_database()`
  or `create_app(settings=Settings(...), start_workers=False)`, and mock SSH/
  network/remote adapters. Never connect to real servers or use real
  credentials/tokens/private keys/IPs.
- Use documentation placeholder hosts (`203.0.113.10`, `198.51.100.20`) and
  synthetic keys/names (`alice`, `test-user`, etc.).
- Add tests for new behavior:
  - API routes, Pydantic validation, Basic auth, job locks/conflicts, DI
    container, logging env/path in `tests/test_api.py`
  - backend-layer/ported legacy coverage in `backend/tests/`:
    `test_legacy_activity.py` (parser/scrape/overview/metrics),
    `test_legacy_management.py` (AWG/Xray/Cloudflare config helpers),
    `test_legacy_tower_features.py` (DB portability, tracker, enforcement)
  - shared pytest fixtures are in `tests/conftest.py` and
    `backend/tests/conftest.py`
- Tests should not depend on Docker, systemd, SSH servers, or the network. If
  behavior involves SSH, test pure parsers/policy builders or monkeypatch the
  operation adapter/use case. Job tests should release blocking events in
  `finally` blocks so executor threads do not leak.
- Application data access uses the SQLModel ORM; tests should use ORM sessions
  or API helpers rather than adding raw SQL queries.

## After every edit

- If test commands, coverage scope, fixtures, or behavior change, update the
  affected docs (`docs/README.md`, `docs/operations/deployment.md`, and the
  feature page) in the same change.
- Keep docs examples in sync with actual test commands (`python -m pytest`) and
  test file names.
- Do not write runtime data, `.db` files, `__pycache__`, `.pytest_cache`, or
  secrets into Git; `.gitignore` covers them but keep the tree clean.
