# Protocols, configs and containers

Upstream implementations and related projects are referenced by public links in
the [Amnezia ecosystem](../knowledge/amnezia-ecosystem.md).

## AmneziaWG (AWG / AWG2)

- Server container default: `amnezia-awg2`; config inside container:
  `/opt/amnezia/awg/awg0.conf`; names in `/opt/amnezia/awg/clientsTable`; keys
  under `/opt/amnezia/awg/*.key`.
- Supports AmneziaWG 3.1 obfuscation parameters (`Jc`, `Jmin`, `Jmax`, `S1-S4`,
  `H1-H4`, `I1-I5`, `HeaderProtectionKey`, `ContentPaddingAddition`,
  `RekeyAfterTime`, `RekeyTimeout`, `RejectAfterTime`, `KeepaliveTimeout`,
  `MaxHandshakeAttempts`, `RandomTrailers`, `DisableCookies`).
- New tower-provisioned servers default `RandomTrailers = off` and
  `DisableCookies = off` for compatibility with older AmneziaWG 3.0 clients:
  those clients send exact-size handshake initiations (accepted by a 3.1 server)
  but drop handshake responses extended with random trailers, leaving the app
  showing "connected" while no traffic decrypts. Keep `RandomTrailers` off on
  both server and client config (regenerate the client config after changing an
  existing server).
- Users are peers: public key, optional preshared key, `AllowedIPs`; private
  keys/PSK for tower-created users are stored locally in `managed_clients`.
- Config generation emits:
  - native `.conf`
  - Amnezia `vpn://` key (Qt `qCompress` + base64url) and chunked QR payloads
  - copy/download links and QR SVG.
- `awg show all dump` is parsed for traffic counters; some AWG builds report
  `latest-handshake = 0`, so activity uses traffic-counter growth as a fallback.
- The `amnezia-awg2` image runs the bundled Go userspace daemon
  (`amneziawg-go`) when the host lacks the AmneziaWG kernel module; the
  `ip link add ... type amneziawg` / "Missing WireGuard kernel module" fallback
  lines are expected on such hosts and AWG still runs normally. Container
  startup sets only `WG_QUICK_USERSPACE_IMPLEMENTATION=amneziawg-go` and
  explicitly unsets `WG_PROCESS_FOREGROUND`: `awg-quick` waits for
  `amneziawg-go` to daemonize before configuring addressing, routes, interface
  UP state and firewall rules, so foreground mode makes `awg-quick` hang and
  leaves `awg0` DOWN with no traffic. `/opt/amnezia/awg` stays at mode `700`
  with `awg0.conf` and key files at mode `600` (no world-readable warning).
- Client endpoint can be overridden per server (for example a LAN port-hopping
  relay).

## Xray (VLESS + REALITY / WebSocket)

- Server container default: `amnezia-xray`; config `/opt/amnezia/xray/server.json`;
  names `/opt/amnezia/xray/clientsTable`; key files `xray_private.key`,
  `xray_public.key`, `xray_short_id.key`, `xray_uuid.key`, plus
  `tls_cert.pem`/`tls_key.pem`/`tls_fingerprint` for TLS mode.
- Default server mode: VLESS + REALITY on TCP 443 (`xtls-rprx-vision`, SNI
  configurable, typically `dl.google.com`).
- Users are UUID entries in `server.json` inbound `settings.clients`; no
  per-user private key is needed, so configs can be generated for existing
  users directly.
- Per-server **Xray config** (stored in `server_services.config_json`, edited
  in Services → Xray core) mirrors the Amnezia client mode fields:
  - `release` — Xray release tag downloaded into `amnezia-xray:latest`
    (validated `vYY.MM.DD`, default `v26.10.31`); the Dockerfile passes the
    selected archive name as `ARG XZIP`/`--build-arg XZIP` so the download URL
    is always valid.
  - `port` (default 443), `transport` (`raw`/`xhttp`/`mkcp`), `security`
    (`reality`/`tls`/`none`), `flow` (`""`/`xtls-rprx-vision`/
    `xtls-rprx-vision-udp443`, only for raw + reality/tls; server side stores
    the base vision flow while clients receive the requested `-udp443` variant).
  - `sni` (REALITY destination/site + SNI), `fingerprint` (`chrome`, `firefox`,
    `safari`, `ios`, `android`, `edge`, `360`, `qq`, `random`), `alpn` (`h2`,
    `http/1.1`, `h2,http/1.1` for TLS).
  - XHTTP: `xhttp_mode` (`auto`/`packet-up`/`stream-up`/`stream-one`),
    `xhttp_host`, `xhttp_path`, `xhttp_uplink_method` (`POST`/`PUT`/`PATCH`),
    `xhttp_disable_grpc`, `xhttp_disable_sse`; uses Amnezia-compatible xPadding.
  - mKCP: `mkcp_tti` (10–100), `mkcp_mtu` (576–1460),
    `mkcp_uplink_capacity`, `mkcp_downlink_capacity`, `mkcp_cwnd_multiplier`,
    `mkcp_max_sending_window`; mKCP does not support REALITY (use TLS or None).
- Saving settings stores them locally. **Apply config / restart** writes a
  validated `server.json` (`xray -test`), preserves existing clients and
  `clientsTable`, updates client flows, and recreates the container with the
  configured port. **Reinstall** rebuilds the image and rewrites config.
  TLS mode creates a self-signed certificate on the server and pins its SHA-256
  fingerprint in generated client configs.
- Config generation emits:
  - normalized native Xray client JSON for raw/xhttp/mkcp and
    reality/tls/none
  - `vless://` share link + QR (native clients such as v2rayNG/NekoBox/Hiddify)
  - Amnezia `vpn://` key/chunked QR (Amnezia app Xray container metadata with
    transport/security/flow/SNI/fingerprint/ALPN/xhttp/mkcp fields).
- When a server's Cloudflare agent is configured with a complete Worker
  endpoint, configs automatically switch to VLESS + WebSocket + TLS through the
  Worker host (see [Cloudflare Worker](../operations/cloudflare-worker.md)).
  AmneziaWG UDP configs always use the direct server endpoint.

## Cloudflare Xray origin

- Container `amnezia-xray-cf` listens on TCP `8080` with the configured
  WebSocket path and mirrors live Xray UUIDs.
- Synced by Cloudflare service actions/deploy/provision; used only when
  Cloudflare Worker mode is enabled in config generation.

## Amnezia DNS

- Container `amnezia-dns` (healthy state reported); internal Docker address
  commonly `172.29.172.254`. Provisioned by `install_dns`.

## Telegram MTProxy (`telegram_mt`)

- Container `amnezia-mtproxy`.
- Default standard port `8443` (because Xray uses 443); configurable port,
  secret, and FakeTLS domain (default `googletagmanager.com`).
- Link format: `tg://proxy?...` / `https://t.me/proxy?...` (with `ee...` secret
  for FakeTLS). Shared server-level link.

## Telegram Web proxy (`telegram_web`)

- Container `amnezia-tproxy`.
- Requires a hostname and ACME email with reachable ports 80/443 (TLS/ACME).
- Link format: `tg://webproxy?...` / `https://t.me/webproxy?...`.
- TProxy needs port 443, which conflicts with Xray unless traffic is
  fronted/routed differently; provisioning marks it skipped until hostname and
  ACME email are set.

## Config endpoints and naming

- Server-level endpoint overrides apply to generated AWG/Xray configs.
- `clients.json` aliases override server names for activity display; panel-user
  and raw-user names are written to server `clientsTable` (see
  [user names](user-names.md)).
