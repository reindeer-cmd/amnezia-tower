# Client and config compatibility

## Amnezia app

- AWG users export as native `.conf` and as Amnezia `vpn://` keys (Qt
  `qCompress` + base64url). Large `vpn://` payloads are split into ordered QR
  chunks; scan all chunks in order in the Amnezia app.
- Xray users can be exported for the Amnezia app as a `vpn://` payload carrying
  an Xray container config (third-party import style).
- When Cloudflare Worker mode is enabled, Xray configs use VLESS + WebSocket +
  TLS through the Worker; otherwise direct VLESS + REALITY is generated.
- Server-side user names shown in Amnezia come from `clientsTable`; the tower
  writes/reads the same format (see [user names](../reference/user-names.md)).
- Verified format reference: [amnezia-client](https://github.com/amnezia-vpn/amnezia-client)
  (Linux client 5.1.0.6 era; Xray server config uses VLESS + REALITY with
  `xtls-rprx-vision`).

## Native Xray clients

- `vless://` share links plus QR and normalized Xray client JSON are generated
  for clients such as v2rayNG, NekoBox, Hiddify.
- Direct mode: VLESS + REALITY (`security=reality`, `flow=xtls-rprx-vision`,
  SNI/fingerprint/public key/short id from server config).
- Cloudflare mode: VLESS + WebSocket + TLS pointing at the Worker hostname,
  optional edge IP override, WS path and host header from server config.
- No per-user Xray private key is needed; configs are regenerated from the UUID.

## AmneziaWG 3.1

- Preserves all AWG 3.1 obfuscation parameters present in `[Interface]` and
  renders them back in the same order when managing peers.
- Handles users created in the Amnezia app and tower-created users; tower
  created users store client private keys/PSKs locally for config generation.
- Existing AWG users created outside the tower have no locally stored private
  key; reset/create a config to generate new keys (old device config stops
  working).

## Telegram proxies

- MTProxy links use `tg://proxy?...` and `https://t.me/proxy?...`; FakeTLS
  secrets are prefixed with `ee` and include the hex-encoded domain.
- Web proxy links use `tg://webproxy?...` / `https://t.me/webproxy?...`.
- Telegram links are shared server-level links, not per-user credentials.

## Versioning

- Tower database schema version is tracked in `tower_meta.schema_version`.
- Upstream Amnezia/Xray versions can evolve; when a probe or generated config
  stops matching, compare against the public upstream repositories listed in
  [the ecosystem doc](amnezia-ecosystem.md) and update docs/tests with the change.
