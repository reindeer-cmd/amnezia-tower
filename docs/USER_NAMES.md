# Where Amnezia stores user/client names

Verified against the Amnezia client source
(`client/core/controllers/selfhosted/usersController.cpp`) and the self-hosted
server containers (`amnezia-awg2`, `amnezia-xray`) on 2027-01-01.

## Server-side storage

When a user/client is created or renamed in the Amnezia app, the client uploads
a JSON file **into the VPN container**:

```
/opt/amnezia/<protocol>/clientsTable
```

* AWG / AmneziaWG: `amnezia-awg` or `amnezia-awg2` ->
  `/opt/amnezia/awg/clientsTable`
* Xray: `amnezia-xray` -> `/opt/amnezia/xray/clientsTable`
* OpenVPN: `/opt/amnezia/openvpn/clientsTable`
* WireGuard: `/opt/amnezia/wireguard/clientsTable`

The path is built in `UsersController::appendClient()` / `renameClient()` as
`/opt/amnezia/%1/clientsTable` where `%1` is the container type
(`awg` for both `Awg` and `Awg2`).

### Format

Current format is a JSON array:

```json
[
  {
    "clientId": "<peer WireGuard public key or Xray UUID>",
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

* `clientId` for AWG is the peer's **public key**, matching the public key in
  `awg show all dump` and in the `[Peer]` section of `awg0.conf`.
  For Xray it is the client UUID from `server.json`.
* `userData.clientName` is the name shown in the Amnezia app.
* `userData.allowed_ips` is optional (the app only writes it for peers that
  have been scraped/handshaked at least once). Older tables can be an object
  keyed by `clientId` with `userData`-like values; the dashboard parser accepts
  both forms.

The legacy/empty `clientsTable` is migrated by the app on first update:
it reads existing public keys from `awg0.conf` and assigns `Client N` names,
then writes the array format back.

Xray names are stored the same way in `/opt/amnezia/xray/clientsTable`
(`clientId` = UUID). Xray's `server.json` only contains client UUIDs and no
display names, so `clientsTable` is the only server-side name source there too.

## How the dashboard loads names

The dashboard reads `clientsTable` on every scrape cycle, best effort:

1. If `AWG_CLIENTS_COMMAND` is set, it runs that shell command and parses its
   stdout as `clientsTable` JSON. Typical values:
   * systemd/host deployment:
     `AWG_CLIENTS_COMMAND=/usr/bin/docker exec amnezia-awg2 cat /opt/amnezia/awg/clientsTable`
   * custom/remote setup: any command that prints the JSON table.
2. Otherwise, if the Docker socket is available (Docker deployment, or host
   with access to `/var/run/docker.sock`), it runs `cat <path>` inside each
   configured container via the Docker exec API. The path defaults to
   `/opt/amnezia/awg/clientsTable` for `amnezia-awg*` and can be overridden
   with `AWG_CLIENTS_PATH`.

If the command/file/socket is missing or fails, the error is only logged at
debug level and scraping continues normally with fallback names.

### Name priority and matching

1. `clients.json` alias/name (existing mechanism, highest priority override),
   matched by `public_key` (exact or >=8-char prefix) or `allowed_ip`.
2. `clientsTable` name from the server, matched by peer public key
   (`clientId`) first, then by `allowed_ips`/`allowed_ip`.
3. Fallback: `Peer <allowed_ip>` (or `Peer <public-key prefix>`).

The chosen source is exposed in `/api/overview` per peer as `name_source`
(`clients.json`, `amnezia`, or `fallback`); `name` is the display name and
`alias` remains the stored resolved alias field for compatibility.

## Deployment notes

* **systemd (`install.sh`)**: the env file now includes
  `AWG_CLIENTS_COMMAND=<docker> exec <container> cat /opt/amnezia/awg/clientsTable`.
  Existing installs keep their old env file; add that line manually (and
  restart the service) if names are not shown.
* **Docker (`docker-compose.yml`)**: works automatically through the mounted
  `/var/run/docker.sock`; `AWG_CLIENTS_COMMAND` and `AWG_CLIENTS_PATH` can be
  set as optional overrides.
* **No dashboard-side rename UI** was added because names are available
  server-side from Amnezia; use `clients.json` for manual overrides.
