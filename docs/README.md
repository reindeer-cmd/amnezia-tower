# Amnezia Tower documentation

This folder is the project's working knowledge base and source of truth. Read it
before changing code, and update the affected pages whenever behavior, APIs,
configuration, schema, workflows, or limitations change.

## Reading order for agents and contributors

1. [`../AGENTS.md`](../AGENTS.md) — repo rules, commands, and safety checks.
2. [`../HOWTO.md`](../HOWTO.md) — complete setup, run and database-backend guide.
3. This index and the category relevant to the task.
4. [`AGENTS.md`](AGENTS.md) — documentation maintenance rules.
5. The code and tests for the area being changed.

## Standard categories

| Category | Contents |
|---|---|
| [`architecture/`](architecture/) | System structure, database schema, background jobs |
| [`operations/`](operations/) | Deployment and operator workflows (servers, users, backups, Cloudflare) |
| [`reference/`](reference/) | Configuration, API routes, protocols, user-name storage |
| [`troubleshooting/`](troubleshooting/) | Connectivity findings and port-hopping workarounds |
| [`knowledge/`](knowledge/) | Amnezia ecosystem links, compatibility, known limitations |

## Architecture

- [System overview](architecture/overview.md) — components, threads, data flow.
- [Database](architecture/database.md) — SQLite/PostgreSQL backends, Alembic migrations, tables, metadata/versioning, retention.
- [Background jobs](architecture/background-jobs.md) — job queue, progress, target locks.

## Operations

- [Complete setup and run guide (HOWTO)](../HOWTO.md) — Docker/SQLite/PostgreSQL setup, migrations, local dev, troubleshooting.
- [Deployment](operations/deployment.md) — local Docker run, volumes, health, Compose watch dev mode, upgrades.
- [Server management](operations/server-management.md) — add/probe/provision servers, services, history.
- [User management](operations/user-management.md) — server users, panel users, quotas, offline enforcement.
- [Database backup and migration](operations/database-backup.md) — export/import rules and validation.
- [Cloudflare Worker](operations/cloudflare-worker.md) — origin sync, Worker deploy, API token scopes.

## Reference

- [Configuration](reference/configuration.md) — environment variables, defaults, config files.
- [HTTP API](reference/api.md) — routes, methods, background-job responses.
- [Protocols and containers](reference/protocols.md) — AWG, Xray, DNS, Telegram proxies, Cloudflare, TUN/TProxy.
- [User/client names](reference/user-names.md) — `clientsTable` format and name resolution.

## Troubleshooting

- [Connectivity and UDP flow limit](troubleshooting/connectivity.md) — observed 6-packet UDP behavior and fixes.
- [AmneziaWG port hopping](troubleshooting/port-hopping.md) — relay design and constraints.

## Knowledge

- [Amnezia ecosystem](knowledge/amnezia-ecosystem.md) — upstream projects and global links.
- [Compatibility](knowledge/compatibility.md) — Amnezia app and native client config formats.
- [Known limitations](knowledge/limitations.md) — tracking, shaping, proxy, and deployment limits.

## Documentation rules

- Treat `docs/` as living project documentation, not a static dump. If code
  changes behavior, update the relevant page here in the same change.
- Do not commit real credentials, private keys, tokens, database files, real
  server IPs, or personal usernames. Use documentation placeholders such as
  `203.0.113.10` and `example`.
- Link to upstream Amnezia projects using public global URLs (for example
  `https://github.com/amnezia-vpn/...`), never local clone paths.
- Keep pages in the right category; do not put unrelated knowledge in one
  giant file. Add cross-links instead.
- Prefer relative links inside `docs/` and keep commands copy-pasteable.
