# User/client names in Amnezia

The tower reads user display names from Amnezia's server-side `clientsTable`.
The format was verified against the
[amnezia-client](https://github.com/amnezia-vpn/amnezia-client) source
(self-hosted users controller) and the server containers
(`amnezia-awg2`, `amnezia-xray`).

## Server-side storage

When a user/client is created or renamed in the Amnezia client, it uploads a
JSON file into the VPN container:

```text
/opt/amnezia/<protocol>/clientsTable
```

| Protocol | Container | Path |
|---|---|---|
| AmneziaWG / AWG2 | `amnezia-awg` or `amnezia-awg2` | `/opt/amnezia/awg/clientsTable` |
| Xray | `amnezia-xray` | `/opt/amnezia/xray/clientsTable` |
| OpenVPN | `amnezia-openvpn` | `/opt/amnezia/openvpn/clientsTable` |
| WireGuard | `amnezia-wireguard` | `/opt/amnezia/wireguard/clientsTable` |

The path is built as `/opt/amnezia/<container-type>/clientsTable`; AWG and AWG2
both use the `awg` folder.

### Format

Current format is a JSON array:

```json
[
  {
    "clientId": "<AWG public key or Xray UUID>",
    "userData": {
      "clientName": "Alice",
      "allowed_ips": "10.8.1.2/32",
      "creationDate": "Fri Jan 1 09:43:09 2027",
      "dataReceived": "363 B",
      "dataSent": "296 B"
    }
  }
]
```

- For AmneziaWG, `clientId` is the peer **public key** (matching `awg show all
  dump` and the `[Peer]` block in `awg0.conf`).
- For Xray, `clientId` is the client UUID from `server.json`.
- `userData.clientName` is the display name used by the Amnezia app.
- `userData.allowed_ips` is optional; the app writes it for peers that have
  been seen. Older installations may use an object keyed by `clientId`; the
  tower parser accepts both forms.
- Xray's `server.json` contains UUIDs without display names, so
  `clientsTable` is the server-side name source for Xray too.

## How the tower resolves names

1. `clients.json` manual override (highest priority), matched by `public_key`
   (exact or at least 8-character prefix) or `allowed_ip`.
2. `clientsTable` name from the server, matched by `clientId` first, then by
   `allowed_ips`/`allowed_ip`.
3. Fallback display name (`Peer <allowed_ip>` or peer-key prefix).

`GET /api/overview` exposes `name_source` (`clients.json`, `amnezia`, or
`fallback`) per peer.

## How the dashboard loads the table

- If `AWG_CLIENTS_COMMAND` is set, the command's stdout is parsed as
  `clientsTable` JSON.
- In the default local-Docker + remote-SSH setup, the collector reads
  `clientsTable` from the first configured server over SSH and caches it briefly
  to avoid duplicate SSH calls.
- `AWG_CLIENTS_COMMAND`, `AWG_CLIENTS_PATH`, and `CLIENTS_FILE` are optional
  overrides (see [configuration](../reference/configuration.md)).
- If the table is unavailable, scraping continues with fallback names.

## Renaming users

- Raw server users can be renamed in the server workspace:
  **Users & Configs → AmneziaWG / Xray → Rename**.
- Unified panel users can be renamed in **Users**; the sync job updates the
  server account and `clientsTable`.
- `clients.json` remains available for manual aliases in the activity view.
