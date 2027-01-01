# Frontend agent instructions (Vue 3 + Vite)

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), and relevant docs:
   [`docs/architecture/overview.md`](../docs/architecture/overview.md),
   [`docs/reference/api.md`](../docs/reference/api.md),
   [`docs/architecture/background-jobs.md`](../docs/architecture/background-jobs.md),
   and the operator page for the feature.
2. Inspect `frontend/src/` architecture before edits:
   - `domain/` — types, formatting/constants (framework-free)
   - `infrastructure/` — typed API client/download helpers
   - `application/stores/` — Pinia stores/use cases (activity, jobs, servers,
     database, panel users, workspace, UI/theme/toasts)
   - `presentation/` — App shell, Vue views/components
   - `router.ts` / `main.ts` — routes and app bootstrap.

## Rules

- **Vue 3 + TypeScript + Vite + Pinia + Vue Router**, no jQuery/legacy DOM
  scripts. Keep components focused; call stores/API instead of embedding fetch
  logic in templates.
- **Layering:** domain code must stay framework-free; API calls belong in
  `infrastructure/api.ts`; orchestration/state belongs in Pinia stores;
  presentation components render state and call store actions.
- **Styling:** native CSS in `styles/main.css` + `styles/theme.css`; support
  both themes via `[data-theme="light"]` and `[data-theme="dark"]` variables.
  Use `AppIcon` for minimal inline SVG icons instead of emoji/icon fonts.
- **Jobs/locks:** server/service/user/config/database/Cloudflare actions return
  `202 {"job": ...}`. Use `jobs.submitAndWait`/`waitForJob` and disable controls
  with `jobs.isLocked`/`activeJobFor` (all `locks` are checked). Long-running
  actions refresh affected state after completion.
- **Logs:** use `GET /api/servers/{id}/services/{service}/logs` through
  `workspace.loadLogs()`. Logs are ephemeral UI state only (not jobs, not
  persisted); auto-refresh while open, clear on service switch/unmount.
- **Service forms:** save settings before installing/deploying where required
  (Cloudflare deploy/test, Telegram MT/Web). Telegram Web requires hostname +
  ACME email and a free HTTP/HTTPS host port; show clear errors instead of
  creating a failing job.
- Never inject unescaped server data (`v-html` only for trusted internal icon
  paths). Use `ui.toast` for user feedback and `ui.openConfigModal` for reusable
  config/QR views.
- Do not hardcode real server hosts, credentials, tokens, or personal data; use
  placeholders like `203.0.113.10`.

## Build / verification

- Build frontend into `../static` (git-ignored):
  ```bash
  cd frontend
  npm install          # or make frontend-install
  npm run build        # or make frontend-build
  npm run typecheck
  ```
- Docker builds the frontend automatically in the multi-stage Dockerfile:
  `make start` / `make rebuild`.
- After UI changes, rebuild/inspect the panel and check browser console errors
  plus the relevant views (activity, servers/database, panel users, server
  workspace tabs, services, settings/theme).

## After every edit

Update affected docs in the same change:
- UI flows/architecture/layout -> `docs/architecture/overview.md`
- API assumptions -> `docs/reference/api.md`
- config/env labels -> `docs/reference/configuration.md`
- deployment/Makefile/Docker Compose -> `docs/operations/deployment.md`
- limitations -> `docs/knowledge/limitations.md`
