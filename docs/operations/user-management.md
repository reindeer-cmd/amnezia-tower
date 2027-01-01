# User management

There are two user-management layers:

1. **Raw server users** in a server workspace: **Users & Configs** tab for
   accounts that already exist or are created directly on that server.
2. **Unified panel users** in the sidebar **Users** page: one identity across
   servers/services with limits and automatic server-account synchronization.

## Raw server users

Protocol switcher: **AmneziaWG** / **Xray**.

- List users from the server container.
- Create user: creates a real AWG peer or Xray UUID, updates `clientsTable`,
  and stores AWG private keys locally when needed for later config generation.
- Config/QR: generates native AWG `.conf`, Amnezia `vpn://` key/QR, Xray JSON,
  `vless://` link/QR. Existing AWG users without stored private keys must be
  reset/created to generate a new config.
- Reset: new AWG keys or a new Xray UUID (old config stops working).
- Rename/Delete: updates `awg0.conf`/`server.json` and `clientsTable`.
- All server/user-mutating actions run as background jobs with multi-entity
  locks (server + protocol service; config generation also locks the config
  key).

## Unified panel users

Stored in `panel_users` plus `panel_user_services` assignments.

Fields:

- name, note, enabled
- expiration timestamp
- data limit (GB/bytes)
- speed limit (Mbps; stored/displayed policy, not currently traffic-shaped)
- per-server service assignments:
  - `awg` — AmneziaWG
  - `xray` — Xray VLESS
  - `telegram_mt` — Telegram MTProxy link access (shared server link)
  - `telegram_web` — Telegram Web proxy link access (shared server link)

### Sync flow

Create/update/delete operations start background `user` jobs through the
application `JobService`. Jobs hold the `user:<id>` lock plus `server:<sid>` and
`service:<sid>:awg|xray` locks for each remote assignment so server/service work
cannot race the account sync. Request bodies are validated by Pydantic
(`PanelUserCreate`/`PanelUserUpdate`):

- **Allowed** (`enabled`, not expired, usage under limit):
  - AWG/Xray assignment with no active credential -> creates a real account on
    the server and stores client id/allowed IP (AWG private key remains in
    `managed_clients`).
  - Telegram assignments become active and serve the server's shared proxy link.
- **Blocked** (`disabled`, expired, or AWG usage >= data limit):
  - removes the real AWG peer / Xray UUID from the server;
  - marks assignment blocked and clears the credential client id.
- **Re-enabled / limit raised / expiry extended**:
  - sync job creates the server account again; new config generation is needed
    if keys/UUID changed in the tower DB.
- **Delete**:
  - removes accounts on all assignments, pushes updated offline policies, then
    removes panel user/assignment rows.
- Config button starts a `config` job to produce AWG/Xray config or Telegram
  links for an active assignment.

A tower-side quota worker runs every `QUOTA_INTERVAL` seconds (default 60) and
starts sync jobs when blocked/allowed state or assignments diverge.

### Server-side offline enforcement

So limits keep working while the tower panel is offline, each server gets:

- `/opt/amnezia-tower/user-enforcer.py` (standalone stdlib Python)
- `/opt/amnezia-tower/users.json` (policy snapshot, `0600`)
- `/opt/amnezia-tower/enforcer-state.json` (latest local state, `0600`)
- systemd service/timer `amnezia-tower-enforcer.timer` running every 30s
  (cron fallback if systemd is unavailable)

Policy snapshots include only active panel-user assignments for that server
with enabled/expiry/data-limit fields and the credentials needed to
remove/restore AWG peers (public key, PSK, allowed IP) or Xray UUIDs. The
enforcer only touches users listed in its policy file; it never modifies other
server users.

Enforcement behavior:

- blocked users have AWG peers/Xray clients removed from container config;
- active users are ensured to exist (restores same credentials after a
  temporary block);
- AWG usage is read from `awg show all dump`; the enforcer persists accumulated
  usage across peer removal/counter resets in its state file so a data-limit
  block does not flap back active every 30s;
- expiry/disabled/data-limit checks use the server clock.

Policy pushes happen after panel-user sync jobs and during provisioning.
`enforcement.push_server_policy()` installs/updates the script, policy, timer,
and runs the enforcer once (`run_now=True`).

## Current limits

- Data usage is tracked from AWG peer counters. Xray per-user traffic is not
  accounted for, so Xray-only users cannot be blocked by data limit.
- Speed limit is policy metadata only; AWG `tc` shaping and Xray per-user rate
  limits are not implemented.
- Telegram proxy links are shared server-level links; disabling a panel user
  cannot revoke a link already shared.
- Offline enforcement covers panel users synced to `/opt/amnezia-tower`; raw
  server users are unaffected by the enforcer.

See [known limitations](../knowledge/limitations.md) and the
[HTTP API](../reference/api.md).
