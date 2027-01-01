# Global Service Config Presets — Design

## Intent

Give the tower a global library of reusable service configuration presets so
servers can start/install/apply a service with the current default preset for
that service type, a saved preset, or per-server custom values. Custom values
can be saved back as presets, and a service's settings can update that service
type's global default preset.

Configs are global per service type. There are no per-server default presets.
No bulk export/import of the configs area is in scope; the existing tower DB
export/import backs up presets along with the rest of the tower data.

## Scope

Preset-managed service types: `awg`, `xray`, `telegram_mt`, `telegram_web`,
`cloudflare`, `dns`.

For each service type a preset stores its normal configuration fields, except
server-local secret/auto-generated fields:

- `awg`: port (`0` = auto), subnet, AWG obfuscation/timing parameters
  (`Jc`, `Jmin`, `Jmax`, `S1`–`S4`, `H1`–`H4`, `I1`–`I5`,
  `ContentPaddingAddition`, `RekeyAfterTime`, `RekeyTimeout`,
  `RejectAfterTime`, `KeepaliveTimeout`, `MaxHandshakeAttempts`,
  `RandomTrailers`, `DisableCookies`). Server private key,
  `HeaderProtectionKey`, peers/clients stay per-server.
- `xray`: all existing Xray config fields (release, port, transport, security,
  flow, SNI, fingerprint, ALPN, XHTTP/mKCP tuning).
- `telegram_mt`: port, transport mode, FakeTLS domain, public host, tag,
  workers mode/workers. Server `secret` stays per-server.
- `telegram_web`: hostname, ACME email, carrier mode, ports, workers. Server
  `secret` stays per-server.
- `cloudflare`: enabled, account ID, worker name/host/edge IP, ws path,
  origin host/port. API token stays per-server.
- `dns`: container name (existing config shape).

## Data model

New table `config_presets`:

| Column | Notes |
|---|---|
| `id` | PK |
| `service` | one of the service IDs above |
| `name` | unique per service |
| `description` | free text |
| `config_json` | validated preset field JSON |
| `is_default` | one default per service (enforced in application logic) |
| `created_at`, `updated_at` | unix seconds |

Migration seeds one built-in default preset per service from the current
hardcoded defaults (including AWG `RandomTrailers=off` / `DisableCookies=off`).

`server_services` gains:

- `config_mode`: `"default"`, `"preset"`, or `"custom"` (migrated existing rows
  become `"custom"` to preserve current behaviour; absent rows resolve as
  `"default"`).
- `preset_id`: nullable saved preset id, used when `config_mode == "preset"`.

`config_json` continues to hold local fields and the last saved custom config.
Effective config resolution per service:

- `default` -> service's global default preset values + server-local secrets
- `preset` -> selected saved preset values + server-local secrets
- `custom` -> stored server `config_json`

Preset values win over stored preset fields for modes default/preset; local
secret fields are always taken from the server row. Service-specific defaults
fill any missing fields, then existing normalization/validation runs.

Schema version bumps from 6 to 7 with SQLite/PostgreSQL-compatible Alembic
migration.

## API

- `GET /api/config-presets?service=...` — list presets (default first).
- `POST /api/config-presets` — create custom preset (`service`, `name`,
  `description`, `config`).
- `PATCH /api/config-presets/{id}` — edit name/description/config.
- `DELETE /api/config-presets/{id}` — delete non-default preset; server rows
  referencing it fall back to `default`.
- `POST /api/config-presets/{id}/default` — mark it as default for its service
  (clears the previous default in one transaction).
- Extend service config GET/status payloads with `config_mode`, `preset_id`,
  `preset_name`, and `default_preset` metadata.
- Extend `PATCH /api/servers/{id}/services/{service}` to accept
  `config_mode` / `preset_id` alongside existing config fields; editing custom
  fields sets `config_mode="custom"`.
- `POST /api/servers/{id}/services/{service}/default-config` — validate current
  submitted config, strip local secrets, update the global default preset for
  that service type, and set this server service to `default` mode.
- `POST /api/servers/{id}/services/{service}/save-preset` — validate current
  submitted config, strip local secrets, create a new saved preset with name +
  description, and select it for this server service.

All mutating preset operations validate service config using existing service
normalizers/validators. Preset writes are transactional; locks are not needed
for global preset CRUD beyond DB transactions, but server service config
changes still respect existing server/service job locks.

## Installer/action behaviour

Every service installer/action resolves the effective config for that server
service through the shared resolver instead of only hardcoded defaults/row
values. New servers/services use the global default preset by default.
Changing the global default does not silently rewrite running containers; it
affects the next install/apply/provision action and what Default mode displays.
AWG apply updates the existing interface config while preserving server keys
and clients.

## UI

- New sidebar **Configs** page (`/configs`) with tabs per service type. Shows
  preset cards/rows with name, description, Default badge, actions Edit,
  Duplicate, Make default, Delete; Add config. Editing uses the same service
  config fields as server services. No bulk export/import UI.
- **Server → Services**: config mode selector (`Default — <name>`, saved
  presets, `Custom`) at the top of each service config form. Selecting a
  preset loads its values; editing a field switches to Custom. Buttons:
  - **Save settings** — save selection/custom values for this server.
  - **Update default config** — write current validated values into the
    service type's global default preset and select Default on this server.
  - **Save as new config** — name + description prompt/inline form, creates a
    reusable global preset and selects it on this server.
- Show current preset/default name and description in the service header/meta.
- Add AWG config form in Services using the AWG preset fields (existing AWG
  config is displayed/editable with server keys preserved).
- Keep existing theme/design language, responsive layouts, and light/dark
  contrast.

## Non-goals

- Per-server default presets.
- Bulk export/import of presets or configs area.
- Sharing server secrets/private keys in global presets.
- New Amnezia client protocols outside the tower's existing service types.
- Per-user client config storage (remains generated on demand).

## Testing

Backend: preset CRUD/validation, one default per service, seed migration,
mode resolution with preserved secrets, update-default and save-preset
endpoints, delete fallback, AWG/Xray/Telegram/Cloudflare/DNS config resolution,
SQLite + optional PostgreSQL migration coverage. Frontend: typecheck/build and
basic UI flow checks. Update docs (operations, API, architecture, database,
protocols/user management as affected).
