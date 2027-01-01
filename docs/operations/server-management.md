# Server management

Servers are managed from **All servers** and the per-server workspace sidebar.
When no server exists yet, the **Overview** page hides the activity overview and
shows only the add-server section.

## Add and configure a server

Required fields:

- Name
- SSH host, port (default 22), user (usually `root`)
- SSH authentication mode (`ssh_auth`):
  - `password` (default) — requires `ssh_password` for a new server (leave
    empty on edit to keep the current password).
  - `key` — uses the local system SSH keys and an optional forwarded SSH agent;
    no password is required or stored (`ssh_password` is cleared).
- AWG container name (default `amnezia-awg2`)
- Xray container name (default `amnezia-xray`)
- Client endpoint overrides (optional host/port for generated configs, useful
  for port-hopping relays or NAT)
- Client DNS (default `1.1.1.1, 8.8.8.8`)

Saving (`POST /api/servers`) runs as a background `create-server` job locked to
`server:new`: it tests SSH connectivity, stores the server, and probes it. The
API returns `202 {"job": ...}` and the UI waits for the job result. Editing a
server runs as a background job and locks the `server:<id>` target. Password
auth stores the SSH password in the configured DB via the ORM and never returns
it from the API (`has_password` is exposed without the secret). Key auth uses
`~/.ssh` inside the panel container (Docker Compose mounts the host key
directory read-only) plus a forwarded `ssh-agent` socket when available;
passphrase-protected keys require the agent. Switching auth modes clears or
requires a new password accordingly. The server API exposes `ssh_auth` and
`has_password`.

## Probe and server workspace

`POST /api/servers/{id}/probe` or the workspace Refresh action re-reads:

- Docker/container status
- AWG config, port, public key, subnet, users, `clientsTable`
- Xray `server.json`, `clientsTable`, keys, users
- Service container statuses

Workspace tabs:

- **Dashboard** — summary cards, service shortcuts, and per-server history.
- **Services** — one selected service at a time with its config, status,
  actions, links, and logs.
- **Users & Configs** — native server AWG/Xray users and configs (separate from
  unified panel users).
- **Settings** — server connection details, edit/delete, provisioning choices.

## Services

Supported per-server services (`service` IDs):

| ID | Container | Purpose |
|---|---|---|
| `awg` | server `container` (default `amnezia-awg2`) | AmneziaWG VPN |
| `xray` | server `xray_container` (default `amnezia-xray`) | Xray VLESS + REALITY/WS |
| `cloudflare` | `amnezia-xray-cf` | Xray WebSocket origin for Cloudflare Worker |
| `dns` | `amnezia-dns` | Amnezia DNS container |
| `telegram_mt` | `amnezia-mtproxy` | Telegram MTProxy |
| `telegram_web` | `amnezia-tproxy` | Telegram Web proxy (requires hostname + ACME email + ports 80/443) |

Service config/actions:

- `GET /api/servers/{id}/services` — all service statuses/configs.
- `GET|PATCH|POST /api/servers/{id}/services/{service}` — read/update service
  config (`ServiceConfigUpdate` Pydantic model; config updates are stored
  locally and check server/service locks first).
- `POST /api/servers/{id}/services/{service}/{action}` — background job with
  actions such as `install`, `configure`, `apply`, `reinstall`, `start`, `stop`,
  `restart`; Cloudflare adds `deploy` and `test`. Jobs hold both the server and
  service locks.
- `GET /api/servers/{id}/services/{service}/logs` — fast synchronous container
  logs. The UI fetches logs directly (auto-refreshing while open), clears them on
  service switch/unmount, and never stores them in jobs/DB. Containers
  created by current installers use rotated `json-file` logs; older containers
  created with `--log-driver=none` show a prompt to reinstall to enable logs.
- Telegram Web proxy forms are saved automatically before install; hostname +
  ACME email are required and host-port conflicts (for example Xray on 443) are
  rejected with a clear error.
- Xray core has a config form mirroring the Amnezia client mode fields
  (`port`, `transport` raw/xhttp/mkcp, `security` reality/tls/none, `flow`,
  `sni`, `fingerprint`, `alpn`, XHTTP mode/host/path/uplink method/header flags,
  mKCP tuning and pinned `release`). Saving stores config locally; **Apply
  config / restart** writes/validates `server.json` while preserving existing
  clients/`clientsTable`, and **Reinstall** rebuilds the image and applies the
  config. See [protocols](../reference/protocols.md).

#### Global service config presets

The sidebar **Configs** page manages global presets for every service type
(`awg`, `xray`, `cloudflare`, `dns`, `telegram_mt`, `telegram_web`). Each preset
has a name, description, validated config fields and an `is_default` flag; there
is exactly one default preset per service type. Server secrets/keys (AWG
private/HeaderProtectionKey, Telegram secret, Cloudflare API token) stay local
to a server and are never stored in presets.

Each server service stores `config_mode`:

- `default` — resolve from the service type's global default preset
- `preset` — resolve from the selected saved preset (`preset_id`)
- `custom` — use the per-server `config_json` snapshot

In **Server → Services** the config-source selector chooses Default, a saved
preset, or Custom. **Save settings** stores the selection/mode; editing fields
in Default/preset mode saves as Custom. **Update default config** validates the
current fields and updates the global default preset for that service type
(applying Default mode to the server). **Save as new config** stores current
fields with name + description as a reusable global preset. Deleting a preset
falls back any servers using it to Default mode. Existing server rows migrate
as Custom to preserve current behavior; new services use the global default.

### Fresh-server provisioning

`POST /api/servers/{id}/provision` with:

```json
{
  "services": ["awg", "xray", "dns", "telegram_mt", "cloudflare"],
  "deploy_cloudflare": false
}
```

Provisioning first prepares the server environment before installing any
service: it waits for cloud-init and apt/dpkg locks (retrying lock waits on
fresh VPS instances), refreshes package metadata, installs base dependencies
(`ca-certificates`, `curl`, `gnupg`, `iproute2`, `iptables`, `procps`,
`python3`), installs and starts Docker, verifies the Docker daemon, and enables
IP forwarding. It then installs selected services, syncs Cloudflare origin if
selected, installs/pushes the offline user policy enforcer, and refreshes
service state. TProxy/Web proxy is skipped until a hostname and ACME email are
configured. If server preparation fails, selected services are reported with
the preparation error instead of running partial installers.

## Per-server tracking and history

The Overview page has a **Server health & usage** tab built from tracker
history: resource usage (load, memory, disk), users/traffic, latency, Docker
containers and per-service health cards for every configured server.

A background tower thread polls every configured server over SSH in parallel
(default `TRACKER_INTERVAL=60` seconds). It collects host/OS/uptime/load/CPU/
memory/disk/network counters, Docker and service states, AWG peer/TX/RX
summary, Xray client count, and enforcer state.

- Samples are stored in `server_history` and retained per `RETENTION_DAYS`.
- `GET /api/servers/{id}/history?range=1h|6h|24h|7d|30d` returns the latest
  snapshot plus a downsampled series.
- Server cards/sidebar show tracker reachability (`last_seen`).
- History exists only for times the tower panel itself is running and able to
  reach the server; there is no remote collector service.

## Delete server

Deleting removes the server and its managed clients/history from the local
tower DB. It does **not** stop/remove remote VPN containers, services, or the
remote `/opt/amnezia-tower/` policy/enforcer files; clean those up on the server
manually if the server is being decommissioned.
