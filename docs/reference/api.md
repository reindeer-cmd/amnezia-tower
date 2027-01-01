# HTTP API

All management routes are under `/api/`. If `DASHBOARD_PASSWORD` is set, every
request except `/healthz` requires HTTP Basic auth.

Mutating server/service/user/config/provision actions that touch SSH or run
long work return HTTP `202` with a background job object
`{"job": {"id": ..., "status": "queued", ...}}`. Poll `GET /api/jobs/{id}`.
A locked target returns HTTP `409` with an error message.

## Health, dashboard and metrics

| Method | Path | Notes |
|---|---|---|
| GET | `/` | Dashboard UI |
| GET | `/static/...` | Static assets |
| GET | `/healthz` | `{"ok": true}` |
| GET | `/api/overview?range=1h\|6h\|24h\|7d\|30d` | Legacy activity overview for first server |
| GET | `/metrics` | Prometheus metrics (`amneziawg-exporter`-compatible names) |

## Servers

| Method | Path | Notes |
|---|---|---|
| GET | `/api/servers` | Public server list (no SSH password) |
| POST | `/api/servers` | Create server (sync SSH validation/probe, `201`) |
| GET | `/api/servers/{id}` | Server detail + raw users/Xray/services |
| PATCH | `/api/servers/{id}` | Update server (job) |
| DELETE | `/api/servers/{id}` | Remove server from tower DB (job; remote untouched) |
| POST | `/api/servers/{id}/probe` | Probe over SSH (job) |
| POST | `/api/servers/{id}/install` | Install AWG (job; optional `port`, `subnet`) |
| GET | `/api/servers/{id}/history?range=...` | Per-server tracker history + latest |
| POST | `/api/servers/{id}/provision` | Provision selected services (`services` array, `deploy_cloudflare` bool; job) |

### Services

| Method | Path | Notes |
|---|---|---|
| GET | `/api/servers/{id}/services` | All service statuses/configs |
| GET | `/api/servers/{id}/services/{service}` | Service config + status |
| PATCH/POST | `/api/servers/{id}/services/{service}` | Update service config (sync local config, locked) |
| POST | `/api/servers/{id}/services/{service}/{action}` | Job: `install`, `configure`, `apply`, `reinstall`, `start`, `stop`, `restart`, `logs`; Cloudflare also `deploy`, `test` |

Service IDs: `awg`, `xray`, `cloudflare`, `dns`, `telegram_mt`, `telegram_web`.

### Raw server users

| Method | Path | Body / notes |
|---|---|---|
| GET | `/api/servers/{id}/users?protocol=awg\|xray` | List raw users |
| POST | `/api/servers/{id}/users` | `{"name", "protocol"}`; job returns user+config |
| POST | `/api/servers/{id}/users/config` | `{"client_id", "protocol"}`; job |
| POST | `/api/servers/{id}/users/reset` | `{"client_id", "protocol"}`; job |
| POST | `/api/servers/{id}/users/rename` | `{"client_id", "protocol", "name"}`; job |
| POST | `/api/servers/{id}/users/delete` | `{"client_id", "protocol"}`; job |

## Unified panel users

| Method | Path | Notes |
|---|---|---|
| GET | `/api/users` | List panel users with assignments/usage/status |
| POST | `/api/users` | Create user + assignments; returns `user` + job |
| GET | `/api/users/{id}` | Single panel user |
| PATCH/POST | `/api/users/{id}` | Update fields/assignments (job) |
| DELETE | `/api/users/{id}` | Remove server accounts + panel user (job) |
| POST | `/api/users/{id}/config` | `{"server_id", "service"}`; config/link job |

Panel user fields: `name`, `note`, `enabled`, `expires_at`, `data_limit_bytes`
or `data_limit_gb`, `speed_limit_kbps` or `speed_limit_mbps`, and `assignments`
(`[{"server_id": 1, "services": ["awg", "xray"]}]`).

## Jobs

| Method | Path | Notes |
|---|---|---|
| GET | `/api/jobs?limit=N` | Recent jobs (max 200) |
| GET | `/api/jobs/{id}` | Job details + parsed `result` |

## Database

| Method | Path | Notes |
|---|---|---|
| GET | `/api/db` | `app_id`, `schema_version`, `current_schema_version`, compatibility |
| GET | `/api/db/export` | Download consistent validated SQLite snapshot (checks lock) |
| POST | `/api/db/import` | Raw SQLite body; validates then starts import job (`database:tower` lock) |

## Cloudflare

The legacy `/api/cloudflare` routes operate the global seed settings; per-server
Cloudflare configuration/actions use `/api/servers/{id}/services/cloudflare`.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/cloudflare` | Public global cloudflare settings |
| POST/PATCH | `/api/cloudflare` | Update settings (token write-only) |
| POST | `/api/cloudflare/deploy` | Sync origin + deploy Worker via API |
| POST | `/api/cloudflare/test` | Test Worker `/health` |

## Errors

- `400` invalid input/request; `401` auth required; `404` not found;
  `409` locked target, duplicate name, or rejected lower DB version;
  `413` import file too large; `500` unexpected failure.
- JSON errors have shape `{"error": "message"}`.
