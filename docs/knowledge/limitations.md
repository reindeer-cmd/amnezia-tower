# Known limitations

## Tracking and history

- Per-server history is collected by the tower panel itself. There is no remote
  persistent tracker service, so samples exist only while the tower is running
  and can reach the server.
- Server history retention is `RETENTION_DAYS` (default 30 days); samples are
  downsampled for API responses by range.
- Activity overview (`/api/overview`, `/metrics`) only monitors the
  first configured server, while the per-server tracker covers all servers.

## Panel users and enforcement

- AWG usage is read from peer counters. **Xray per-user traffic accounting is
  not implemented**, so Xray-only users cannot be blocked by data limit.
- Speed limits are stored/displayed policy only: no AWG `tc` shaping or Xray
  per-user rate limiting is applied.
- Offline server-side enforcement covers AWG/Xray accounts listed in
  `/opt/amnezia-tower/users.json`; it does not manage raw server users or revoke
  shared Telegram proxy links.
- Expiry/data limit/disabled enforcement uses the server clock and the last
  policy pushed by the tower. Changes not yet synced cannot be enforced while
  the tower is offline.
- Blocking removes the server account; when re-enabled, the same AWG keys/Xray
  UUID are restored from policy credentials if the account was blocked by the
  offline enforcer, while a tower sync flow may generate new credentials after
  an active block/delete cycle depending on how it was blocked.
- Re-enabled users may need a fresh config if keys/UUID changed.
- Panel-user quota reconciliation in the tower runs every 60s; server enforcer
  runs every 30s.

## Protocols and services

- Telegram Web proxy/TProxy requires a hostname + ACME email and ports 80/443;
  port 443 conflicts with direct Xray unless fronted/routed differently. The UI
  and backend reject host-port conflicts with a clear error before installing.
- Existing containers created by older installs with Docker
  `--log-driver=none` cannot return `docker logs`; the UI shows a friendly
  prompt to reinstall/reconfigure that service. New installs use rotated
  `json-file` logs.
- MTProxy defaults to port 8443 because Xray uses 443.
- Cloudflare origin leg (`amnezia-xray-cf` port 8080) is plain WebSocket unless
  an origin TLS/domain setup is added; client→Cloudflare is TLS.
- Cloudflare API deploy requires a token with Account → Workers Scripts → Edit
  and account access; otherwise deploy manually or use a correctly scoped token.
  Errors from the current token (`No access to the specified resource`) are
  surfaced with this scope hint; a newly scoped token is required to deploy.
- Cloudflare Worker `/health` success does not by itself prove WebSocket/Xray
  data flow; test the actual WS path.
- Deleting a server from the tower does not uninstall remote containers,
  services, or the `/opt/amnezia-tower` enforcer files.

## SSH authentication

- **Local SSH key** auth runs SSH non-interactively inside the panel container
  using the host `~/.ssh` directory mounted read-only by Docker Compose (or
  `SSH_KEY_DIR`). Passphrase-protected keys require an active `ssh-agent` with
  the key loaded and `SSH_AUTH_SOCK` forwarded; the panel cannot prompt for a
  passphrase.
- Only default system/agent keys are tried (OpenSSH default identities); keys
  outside the mounted directory or not loaded in the agent are unavailable.
  The host `~/.ssh/config` is used in local development when owned by the
  running user and not group/world-writable; inside Docker the host-owned
  read-only config is safely ignored (`-F /dev/null`) instead of failing with
  `Bad owner or permissions`.
- Password auth and key auth can be switched per server in the edit modal;
  switching to key auth clears the stored password, switching back requires a
  new password. Key authentication does not store any password in the DB.

## AmneziaWG runtime

- The server runs AmneziaWG inside the `amnezia-awg2` container using the
  bundled Go userspace implementation (`amneziawg-go`) when the host does not
  have the AmneziaWG kernel module loaded. The kernel-module fallback log lines
  are informational; installing the host kernel module is optional and not
  managed by the tower.
- `/opt/amnezia/awg/awg0.conf` and AWG key files are kept `0600` in a `0700`
  directory to avoid weak-permission warnings and protect private keys.

## Xray configuration modes

- Xray service config supports `raw`/`xhttp`/`mkcp` transports,
  `reality`/`tls`/`none` security, vision flow, SNI/site, uTLS fingerprint,
  ALPN, XHTTP tuning and mKCP parameters matching the Amnezia client model.
  mKCP does not support REALITY; use TLS or None.
- TLS mode uses a self-signed certificate generated on the server (inside
  `/opt/amnezia/xray`) and pinned in generated client configs. For public
  clients/domains, a CA-issued certificate is not managed by the panel.
- XHTTP/mKCP/client config generation follows the Amnezia client format; verify
  connectivity with your specific client app after changing transport/security
  modes. Changing modes can invalidate previously issued configs.

## Network/path issues

- Some client network paths limit UDP flows to ~6 packets, breaking direct
  AmneziaWG data; use Xray/TCP or the port-hopping relay documented under
  `troubleshooting/`.
- Some paths also throttle large TCP/TLS uploads to a specific VPS IP outside
  SSH; validate upload behavior before choosing direct vs CDN-fronted Xray.

## Database

- SQLite is the default backend; PostgreSQL is optional via
  `DASHBOARD_DB_BACKEND=postgres`. Both backends share the same SQLModel schema
  and Alembic migrations (`backend/migrations/versions/`).
- Import rejects foreign SQLite files and tower DBs with schema version lower
  than the running panel (currently schema `5`). A newer-version DB is accepted
  and its version is preserved; very new unknown tables/features may not be
  understood by older code. On PostgreSQL import only tables/columns known to
  the current SQLModel metadata are copied.
- Export/import moves the whole tower DB including credentials — secure the
  exported file.
- Database import requires no other active background jobs and reloads UI state
  after completion.
- Pre-Alembic SQLite/PostgreSQL databases are adopted once at startup (missing
  tables/columns added and stamped at head), but schema downgrades are never
  performed.
- Per-job log history is retained only for the latest 200 finished jobs (older
  jobs and their logs are pruned); logs capture step/progress/outcome details
  and never include SSH passwords or API tokens.
- The FastAPI app is designed to run as a **single uvicorn worker**: background
  workers and the job executor are in-process (`JOB_WORKERS` threads). Running
  multiple uvicorn workers would duplicate collectors/tracker/quota loops.
- The Vue frontend is compiled into git-ignored `static/`; the Docker image
  builds it automatically, but local non-Docker runs need `make frontend-build`
  (or `make frontend-dev`) first.
- Logging writes to stdout and a rotating file. If the log path cannot be
  created (permissions/disk), the app falls back to stdout logging with a
  warning; check `LOG_FILE`/`LOG_DIR` and Docker volume permissions.
- The HTTP API is protected by optional Basic auth; TLS termination/reverse
  proxy authentication is the operator's responsibility if exposed beyond
  localhost.
