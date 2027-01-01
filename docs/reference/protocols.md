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
- Users are peers: public key, optional preshared key, `AllowedIPs`; private
  keys/PSK for tower-created users are stored locally in `managed_clients`.
- Config generation emits:
  - native `.conf`
  - Amnezia `vpn://` key (Qt `qCompress` + base64url) and chunked QR payloads
  - copy/download links and QR SVG.
- `awg show all dump` is parsed for traffic counters; some AWG builds report
  `latest-handshake = 0`, so activity uses traffic-counter growth as a fallback.
- Client endpoint can be overridden per server (for example a LAN port-hopping
  relay).

## Xray (VLESS + REALITY / WebSocket)

- Server container default: `amnezia-xray`; config `/opt/amnezia/xray/server.json`;
  names `/opt/amnezia/xray/clientsTable`; key files `xray_private.key`,
  `xray_public.key`, `xray_short_id.key`, `xray_uuid.key`.
- Default server mode: VLESS + REALITY on TCP 443 (`xtls-rprx-vision`, SNI
  configurable, typically `dl.google.com`).
- Users are UUID entries in `server.json` inbound `settings.clients`; no
  per-user private key is needed, so configs can be generated for existing
  users directly.
- Config generation emits:
  - normalized native Xray client JSON
  - `vless://` share link + QR (native clients such as v2rayNG/NekoBox/Hiddify)
  - Amnezia `vpn://` key/chunked QR (Amnezia app third-party Xray container).
- When Cloudflare Worker mode is enabled per server, configs switch to VLESS +
  WebSocket + TLS through the Worker host (see
  [Cloudflare Worker](../operations/cloudflare-worker.md)).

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
