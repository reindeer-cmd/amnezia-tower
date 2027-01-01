# HTTP API

The backend is a FastAPI application. All management routes are under `/api/`.
If `DASHBOARD_PASSWORD` is set, every request except `/healthz` requires HTTP
Basic auth (`DASHBOARD_USER`/`DASHBOARD_PASSWORD`).

- **OpenAPI/Swagger:** `/docs`, `/redoc`, `/openapi.json` (generated from
  Pydantic models and FastAPI routes).
- **Validation:** request bodies are validated by Pydantic models in
  `backend/domain/models.py`; unknown fields are rejected. Validation failures
  return `400 {"error": "..."}` (consistent with the rest of the API).
- **Background jobs:** mutating server/service/user/config/provision/Cloudflare
  actions that touch SSH or run long work return HTTP `202` with a job object
  `{"job": {"id": ..., "status": "queued", "locks": [...], ...}}`. Poll
  `GET /api/jobs/{id}`. Any locked target returns HTTP `409`.

## Health, docs, dashboard and metrics

| Method | Path | Notes |
|---|---|---|
| GET | `/` | Vue dashboard UI (`static/index.html`, built by Vite) |
| GET | `/static/...` | Static assets |
| GET | `/healthz` | `{"ok": true}` (always public) |
| GET | `/docs`, `/redoc`, `/openapi.json` | Swagger/ReDoc/OpenAPI schema |
| GET | `/api/overview?range=1h\|6h\|24h\|7d\|30d` | Activity overview for the first server |
| GET | `/metrics` | Prometheus metrics (`amneziawg-exporter`-compatible names) |

## Servers

| Method | Path | Notes |
|---|---|---|
| GET | `/api/servers` | Public server list (no SSH password; includes `ssh_auth` and `has_password`) |
| POST | `/api/servers` | Create server (`ServerCreate`); **202 job** `create-server` (tests SSH, stores, probes; result `{server, probe}`). `ssh_auth=password` requires `ssh_password`; `ssh_auth=key` uses local SSH keys with no password |
| GET | `/api/servers/{id}` | Server detail + raw users/Xray/services |
| PATCH | `/api/servers/{id}` | Update server (`ServerUpdate`; `ssh_auth=key` clears stored password; switching to `password` requires a new password); 202 job |
| DELETE | `/api/servers/{id}` | Remove server from tower DB; 202 job (remote untouched) |
| POST | `/api/servers/{id}/probe` | Probe over SSH; 202 job |
| POST | `/api/servers/{id}/install` | Install AWG (`ServerInstallRequest`: optional `port`, `subnet`); 202 job |
| GET | `/api/servers/{id}/history?range=...` | Per-server tracker history + latest |
| POST | `/api/servers/{id}/provision` | Provision services (`ServerProvisionRequest`: `services`, `deploy_cloudflare`); 202 job |

### Services

| Method | Path | Notes |
|---|---|---|
| GET | `/api/servers/{id}/services` | All service statuses/configs |
| GET | `/api/servers/{id}/services/{service}` | Service config + status |
| GET | `/api/servers/{id}/services/{service}/logs` | Fast synchronous container logs (`{ok, service, container, logs}`); not a job, not persisted |
| PATCH/POST | `/api/servers/{id}/services/{service}` | Update service config (`ServiceConfigUpdate`; includes `config_mode` default/preset/custom, `preset_id`, AWG fields, and Xray/Telegram/Cloudflare/DNS fields); synchronous local write checking server/service locks |
| POST | `/api/servers/{id}/services/{service}/config/default` | Validate/update the service type's global default preset from this server's fields and select Default mode (`{config}`) |
| POST | `/api/servers/{id}/services/{service}/config/save-preset` | Save current fields as a new global preset (`{name, description, config}`) and select it |
| POST | `/api/servers/{id}/services/{service}/{action}` | 202 job: `install`, `configure`, `apply`, `reinstall`, `start`, `stop`, `restart`; Cloudflare also `deploy`, `test` (a `logs` POST remains for compatibility but returns immediately without persisting) |

Service IDs: `awg`, `xray`, `cloudflare`, `dns`, `telegram_mt`, `telegram_web`.
Service payloads include `config_mode`, `preset_id`, `preset_name` and
`default_preset_name`.

### Config presets

| Method | Path | Notes |
|---|---|---|
| GET | `/api/config-presets?service=...` | List global config presets (default first) |
| POST | `/api/config-presets` | Create preset `{service, name, description, config, is_default?}` |
| PATCH | `/api/config-presets/{id}` | Edit name/description/config/default flag |
| DELETE | `/api/config-presets/{id}` | Delete non-default preset; referencing servers fall back to Default mode |
| POST | `/api/config-presets/{id}/default` | Mark preset as the single default for its service type |

### Raw server users

| Method | Path | Body / notes |
|---|---|---|
| GET | `/api/servers/{id}/users?protocol=awg\|xray` | List raw users |
| POST | `/api/servers/{id}/users` | `{"name", "protocol"}` (`RawUserCreateRequest`); 202 job returning user+config |
| POST | `/api/servers/{id}/users/config` | `{"client_id", "protocol"}`; 202 config job |
| POST | `/api/servers/{id}/users/reset` | `{"client_id", "protocol"}`; 202 job |
| POST | `/api/servers/{id}/users/rename` | `{"client_id", "protocol", "name"}`; 202 job |
| POST | `/api/servers/{id}/users/delete` | `{"client_id", "protocol"}`; 202 job |

Raw-user mutations hold server + protocol-service locks; config generation also
holds the config lock for that client.

## Unified panel users

| Method | Path | Notes |
|---|---|---|
| GET | `/api/users` | List panel users with assignments/usage/status |
| POST | `/api/users` | Create user (`PanelUserCreate`) + assignments; 202 `{"user", "job"}` |
| GET | `/api/users/{id}` | Single panel user |
| PATCH/POST | `/api/users/{id}` | Update fields/assignments (`PanelUserUpdate`); 202 `{"user", "job"}` |
| DELETE | `/api/users/{id}` | Remove server accounts + panel user; 202 `{"job"}` |
| POST | `/api/users/{id}/config` | `{"server_id", "service"}`; 202 config/link job |

Panel user fields: `name`, `note`, `enabled`, `expires_at`, `data_limit_bytes`
or `data_limit_gb`, `speed_limit_kbps` or `speed_limit_mbps`, and `assignments`
(`[{"server_id": 1, "services": ["awg", "xray"]}]`). Sync jobs lock the user
plus AWG/Xray server/service targets for each remote assignment.

## Jobs

| Method | Path | Notes |
|---|---|---|
| GET | `/api/jobs?limit=N` | Recent jobs (limit clamped 1..200) |
| GET | `/api/jobs/{id}` | Job details, all `locks`, and parsed `result` |
| GET | `/api/jobs/{id}/logs?limit=N` | Persistent per-job log history (`{logs: [{id, job_id, ts, level, progress, message}]}`, chronological; limit clamped 1..2000) |

Job objects contain `id`, `kind`, `target_type`, `target_key`, `target`,
`action`, `status`, `progress`, `message`, `error`, timestamps, `locks`, and
`has_result`/`result` depending on whether results were requested.

## Database

| Method | Path | Notes |
|---|---|---|
| GET | `/api/db` | `app_id`, `schema_version`, `current_schema_version`, compatibility, `backend` (`sqlite`/`postgres`), `filename`, password-masked `location` |
| GET | `/api/db/export` | Download consistent validated portable SQLite snapshot from the active SQLite or PostgreSQL backend (checks database lock) |
| POST | `/api/db/import` | Raw SQLite snapshot body; validates then applies it to the active backend via an exclusive import job (`202 {"job": ...}`) |

## Cloudflare

The global `/api/cloudflare` routes operate the seed settings; per-server
Cloudflare configuration/actions use `/api/servers/{id}/services/cloudflare`.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/cloudflare` | Public global Cloudflare settings |
| POST/PATCH | `/api/cloudflare` | Update settings (`CloudflareConfigUpdate`; token write-only) |
| POST | `/api/cloudflare/deploy` | 202 job: sync origin + deploy Worker via API (optional `{"server_id"}`; locks server/service). Worker deploy requires token scope Account → Workers Scripts → Edit; errors include a scope hint |
| POST | `/api/cloudflare/test` | 202 job: test Worker `/health` (optional `{"server_id"}`; locks `cloudflare:global` or server/service) |

## Errors

- `400` invalid input/request/Pydantic validation; `401` auth required; `404`
  not found; `409` locked target, duplicate name, or rejected lower DB version;
  `413` import file too large; `500` unexpected failure (details are logged, not
  returned).
- JSON errors have shape `{"error": "message"}`.
