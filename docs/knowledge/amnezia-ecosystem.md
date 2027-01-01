# Amnezia ecosystem

The tower integrates with the public Amnezia ecosystem. Upstream projects and
protocol tools are referenced by global GitHub URLs so this documentation stays
portable and never points at local clone folders.

Organization: <https://github.com/orgs/amnezia-vpn/repositories>

## Server install, client apps and protocol runtime

| Project | Link | Relevance to the tower |
|---|---|---|
| Amnezia Client | <https://github.com/amnezia-vpn/amnezia-client> | Reference for server install scripts, per-protocol Dockerfiles/container setup, config formats, `clientsTable` naming, Android/Linux clients |
| AmneziaWG Go | <https://github.com/amnezia-vpn/amneziawg-go> | Userspace AmneziaWG implementation used by `amnezia-awg2`; obfuscation parameters and AWG runtime behavior |
| AmneziaWG Tools | <https://github.com/amnezia-vpn/amneziawg-tools> | `awg`/`awg-quick` CLI inside the AWG container (`awg show all dump`, key/config operations) |
| Xray Core (upstream) | <https://github.com/XTLS/Xray-core> | VLESS/REALITY/WebSocket server binary used by the Xray container scripts |
| Amnezia Xray Core fork | <https://github.com/amnezia-vpn/amnezia-xray-core> | Amnezia fork of Xray; server installers may pull upstream Xray releases |
| AmneziaWG Exporter | <https://github.com/amnezia-vpn/amneziawg-exporter> | Metric naming reference (`awg_current_online`, `awg_dau`, `awg_mau`, `awg_status`); tower `/metrics` follows these names |

## Server/protocol container projects

| Project | Link | Notes |
|---|---|---|
| OpenVPN Server | <https://github.com/amnezia-vpn/openvpn-server> | OpenVPN Docker containers |
| Shadowsocks Server | <https://github.com/amnezia-vpn/shadowsocks-server> | OpenVPN over ShadowSocks server container |
| IPsec Server | <https://github.com/amnezia-vpn/docker-ipsec-server> | IKEv2/IPsec container |
| OpenVPN Cloak Server | <https://github.com/amnezia-vpn/openvpn-cloak-server> | OpenVPN over Cloak |
| Cloak | <https://github.com/amnezia-vpn/Cloak> | Obfuscation layer used with OpenVPN Cloak |
| MTProxy | <https://github.com/amnezia-vpn/MTProxy> | Telegram MTProxy container used by `telegram_mt` |
| TProxy | <https://github.com/amnezia-vpn/tproxy> | Telegram Web proxy / transparent proxy container used by `telegram_web` |
| 3rd Prebuilt | <https://github.com/amnezia-vpn/3rd-prebuilt> | Prebuilt third-party libraries for client/server builds |

## Android and Linux client components

| Project | Link | Relevance |
|---|---|---|
| AmneziaWG Android | <https://github.com/amnezia-vpn/amneziawg-android> | Android AWG library |
| Amnezia Xray Bindings | <https://github.com/amnezia-vpn/amnezia-xray-bindings> | Native Xray bindings for clients |
| Amnezia libXray | <https://github.com/amnezia-vpn/amnezia-libxray> | Xray wrapper for client configs |
| OpenVPN PT Android | <https://github.com/amnezia-vpn/openvpn-pt-android> | OpenVPN with pluggable transports on Android |
| Amnezia tun2socks | <https://github.com/amnezia-vpn/amnezia-tun2socks> | tun2socks integration variant |
| libagw | <https://github.com/amnezia-vpn/libagw> | AWG client library dependency |
| config-decoder | <https://github.com/amnezia-vpn/config-decoder> | Amnezia config import/export encoding helper |
| AmneziaWG Linux kernel module | <https://github.com/amnezia-vpn/amneziawg-linux-kernel-module> | Optional kernel module for system AWG |
| AmneziaWG GNOME extension | <https://github.com/amnezia-vpn/amneziawg-gnome-extension> | Optional desktop toggle |

## What the tower implements itself

- SSH orchestration, Docker container management, user/config lifecycle and
  backups using the FastAPI/SQLModel backend stack.
- Amnezia app config compatibility (`vpn://` qCompress/base64url payloads),
  native AWG `.conf`, native Xray JSON, `vless://`, Telegram proxy links.
- Activity/history collection (first-server AWG scrape + per-server tracker),
  panel users, quotas, background jobs and offline server-side policy enforcer.

See [compatibility](compatibility.md) and [limitations](limitations.md).
