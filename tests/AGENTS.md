# Test agent instructions

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), and the docs page for the feature
   being tested (`docs/architecture/`, `docs/operations/`, `docs/reference/`).
2. Inspect existing tests and the code under test; follow existing unittest
   style.

## Rules

- Standard library `unittest` only; no pytest/third-party packages.
- Run from your own local Python virtual environment (each developer creates
  their own; do not commit it):
  ```bash
  python -m unittest discover -s tests -v
  ```
- Tests must be hermetic: use `tempfile.TemporaryDirectory()` for SQLite DBs
  initialized via `app.init_db()`/`management.init_management_db()`, and test
  pure helpers or mock SSH/network calls. Never connect to real servers or use
  real credentials/tokens/private keys/IPs.
- Use documentation placeholder hosts (`203.0.113.10`, `198.51.100.20`) and
  synthetic keys/names (`alice`, `test-user`, etc.).
- Add tests for new behavior:
  - DB metadata/export/import validation in `tests/test_tower_features.py`
  - tracker parsing/history, enforcement policy/config transforms, jobs/locks
  - cloudflare/config helpers in `tests/test_management.py`
  - AWG activity parser/scrape in `tests/test_app.py`
- Tests should not depend on Docker, systemd, SSH servers, or the network. If
  behavior involves SSH, test pure parsers/policy builders or monkeypatch the
  SSH runner.

## After every edit

- If test commands, coverage scope, fixtures, or behavior change, update the
  affected docs (`docs/README.md`, `docs/operations/deployment.md`, and the
  feature page) in the same change.
- Keep docs examples in sync with actual test commands and test file names.
- Do not write runtime data, `.db` files, `__pycache__`, or secrets into Git;
  `.gitignore` covers them but keep the tree clean.
