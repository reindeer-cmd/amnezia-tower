# AmneziaWG port hopping

The port-hopping workaround keeps **AmneziaWG as the VPN protocol** on paths
that limit UDP flows to a handful of packets. Instead of sending all AWG
packets on one UDP 5-tuple, a local UDP relay forwards each packet to the real
server from a fresh outbound source port.

## How it works

1. The AWG client connects to a local relay endpoint (for example
   `127.0.0.1:1717` or a LAN IP on port 1717).
2. For every packet (or every `--rotate` packets), the relay opens/uses an
   outbound UDP socket to the real server `AWG_PORT` (default 37699). A fresh
   source port is a new flow for an ISP/middlebox, resetting the per-flow
   packet allowance.
3. Replies received on any relay socket are forwarded back to the AWG client
   from the relay listen socket, so the client endpoint remains the relay.
4. AWG keys and obfuscation parameters are unchanged; only the outer source port
   rotates.

## Client configuration

- Set the AWG client endpoint to the relay host/port.
- Enable IP split tunneling as **"All except sites"** and exclude the real
  server IP (`<server-ip>/32`) so the relay's own outbound traffic bypasses the
  VPN tunnel. Do not disable split tunneling while using a loopback relay.
- On the server, generated AWG configs can include top-level
  `cascade_endpoint` / `cascade_port` so clients created by the Amnezia app
  point at a LAN relay. The tower's per-server **client endpoint override**
  does the same for configs/QRs it generates.
- For Android on the same LAN, bind the relay to `0.0.0.0` (or a LAN IP),
  allow the port through any local firewall, ensure router/AP client isolation
  is disabled, and put the LAN relay address in the generated config/QR.

## Recommended settings

- `rotate=1` worked in testing; larger rotation intervals (for example
  `rotate=5`) stalled because intermediate packets still hit the flow limit.
- Keep idle sockets short-lived (for example close after ~5s idle, max ~512
  sockets) to avoid file-descriptor exhaustion.
- Run the relay as a user systemd service on a machine that stays online while
  the VPN is used.

## Verification

- Connect with AWG through the relay.
- Check ping, an IP-echo endpoint (should show the VPN server egress), a 1 MB
  HTTPS download, and the tower's traffic counters for the peer.
- Earlier testing with this approach achieved working ping, HTTPS download, and
  normal server/DNS web access through the relay.

## Limitations

- The relay host must be reachable from every client (loopback for the same
  machine, LAN IP + firewall/router rules for phones).
- Per-packet new sockets add overhead; the relay is intentionally lightweight
  Python/stdlib but not zero-cost.
- The UDP flow cap is network-dependent; the relay is only needed on paths that
  exhibit the limit. Xray/TCP 443 is an alternative that avoids it entirely.
- Reverting requires restoring the client config backup and removing the
  server-level endpoint/cascade override if it was changed.
