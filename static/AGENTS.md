# Frontend agent instructions

## Before editing

1. Load the project first: read root [`../AGENTS.md`](../AGENTS.md),
   [`../docs/README.md`](../docs/README.md), and relevant docs:
   [`docs/architecture/overview.md`](../docs/architecture/overview.md),
   [`docs/reference/api.md`](../docs/reference/api.md),
   [`docs/architecture/background-jobs.md`](../docs/architecture/background-jobs.md),
   and the operator page for the feature.
2. Inspect `static/index.html`, `static/style.css`, `static/js/state.js`,
   `static/js/api.js`, `static/js/jobs.js`, and the feature module before edits.

## Rules

- No build step/bundler/npm dependencies. Use native ES modules loaded from
  `static/index.html`; keep imports relative `./...`.
- Shared state is in `static/js/state.js`; use `$()` for element lookup.
- Use `api()` for JSON requests, `esc()` for all dynamic HTML, `showToast()` for
  user feedback. Do not inject unescaped server data.
- Long-running server/service/user/config/database-import/Cloudflare actions
  return a job (`202 {"job": ...}`). Start with `api()`, call `refreshJobs()`,
  await `waitForJob()`, then `refreshJobs()` again and refresh affected views.
  Server creation (`POST /api/servers`) is also a job; wait for it and use
  `done.result`.
- Respect locks: disable controls with `activeJobFor(targetType, targetKey)`
  and show progress/messages; do not allow edits while a target is locked. Job
  payloads include a `locks` array for multi-entity locks; `activeJobFor` checks
  every lock and falls back to the primary target.
- Keep existing visual patterns/classes (`card`, `ghost-btn`, `primary-btn`,
  `badge`, `service-tab`, `job-progress`, etc.) and mobile-friendly layouts.
- Jobs tray/modal and polling live in `jobs.js`; app init/hooks are in
  `main.js`; view switching/sidebar is in `workspace.js`. The legacy activity
  view script is `static/app.js` (loaded by `index.html` alongside the modules).
- Database export/import UI is in `database.js`; binary download/upload uses raw
  `fetch` because responses are files, not JSON.

## After every edit

- Update affected docs in the same change:
  - UI flows/routes/fields -> relevant `docs/operations/*.md` and
    `docs/reference/api.md` if backend/API assumptions change
  - config/env labels -> `docs/reference/configuration.md`
  - layout/UI instructions -> `docs/architecture/overview.md` and/or
    `docs/operations/deployment.md`
  - limitations -> `docs/knowledge/limitations.md`
- Treat `docs/` as the project's working source of truth; never leave docs
  describing old UI behavior.

## Verification

- Rebuild Docker when serving changed static files:
  `docker compose up -d --build`; check `http://127.0.0.1:8080/healthz`.
- Open the panel in a browser (or browser tooling) and check the relevant view
  plus console errors. Verify no JS syntax errors after module edits.
- Do not hardcode real server hosts, credentials, tokens, or personal data in
  UI placeholders; use examples like `203.0.113.10`.
