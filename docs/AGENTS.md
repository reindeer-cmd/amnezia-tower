# Docs / knowledge-base agent instructions

## First steps for every task

1. Read the root [`../AGENTS.md`](../AGENTS.md).
2. Read [`README.md`](README.md) — this folder is the project's working
   knowledge base and source of truth.
3. Read the category pages relevant to the change before editing anything.

## After every code or behavior edit

Update the affected documentation in the same task, even for small changes:

- Architecture layers/DI container/runtime flow/Vue frontend structure/theme/logs UI -> [`architecture/overview.md`](architecture/overview.md)
- API routes, Pydantic models, OpenAPI, error shapes -> [`reference/api.md`](reference/api.md)
- Environment variables/defaults, logging path/level -> [`reference/configuration.md`](reference/configuration.md)
- Schema/migrations/ORM/retention -> [`architecture/database.md`](architecture/database.md)
- Jobs/executor/progress/multi-entity locking -> [`architecture/background-jobs.md`](architecture/background-jobs.md)
- Server/service workflows -> [`operations/server-management.md`](operations/server-management.md)
- User/quota/enforcer behavior -> [`operations/user-management.md`](operations/user-management.md)
- Export/import/version rules -> [`operations/database-backup.md`](operations/database-backup.md)
- Cloudflare behavior -> [`operations/cloudflare-worker.md`](operations/cloudflare-worker.md)
- Deployment/Docker Compose/Makefile/Poetry/frontend build/tests/logs -> [`operations/deployment.md`](operations/deployment.md)
- Protocols/containers -> [`reference/protocols.md`](reference/protocols.md)
- Upstream projects/links -> [`knowledge/amnezia-ecosystem.md`](knowledge/amnezia-ecosystem.md)
- Known limits/workarounds -> [`knowledge/limitations.md`](knowledge/limitations.md) or `troubleshooting/`
- New script or test instructions -> root [`../README.md`](../README.md) if user-facing.

## Rules

- Keep `docs/` organized by the standard categories in [`README.md`](README.md):
  `architecture/`, `operations/`, `reference/`, `troubleshooting/`, `knowledge/`.
- Do not put unrelated information in one large file; split it into the right
  category and cross-link.
- Upstream Amnezia repositories must be referenced by global GitHub URLs only.
  Never refer to local clone folders or machine-specific paths.
- Never write real secrets, tokens, private keys, server IPs, usernames, runtime
  databases, or exported tower databases into docs.
- If a page is superseded, update or remove the stale statements rather than
  leaving contradictory guidance.
