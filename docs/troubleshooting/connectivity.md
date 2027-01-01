# Connectivity troubleshooting

## Symptom

AmneziaWG reports a successful handshake / connected state, but almost no data
flows: the tunnel does not browse, and the server/dashboard sees only
handshake-sized traffic.

## Confirmed failure mode on affected client paths

A tested network path allowed only about **6 UDP packets per 5-tuple flow**
(source IP/port + destination IP/port), then silently dropped further packets on
that flow. A new source or destination port got a fresh 6-packet allowance.
The limit was independent of packet size, content, and rate.

### Why AWG breaks

1. AmneziaWG sends `Jc=5` junk packets plus 1 handshake initiation = **6
   packets**. These pass.
2. The server receives them and replies; the client sees a completed handshake.
3. The next encrypted transport packet is packet #7+ on the same UDP flow and is
   dropped before reaching the server.

### Evidence checklist

- Server-side packet capture shows handshake packets only; client transfer
  counters grow while server peer RX/TX stays at handshake size.
- Sending random UDP packets from one source port to multiple server ports
  (for example 9999, 443, 37699, 53, 8888) gives exactly the first 6 packets per
  destination flow.
- Spaced packets (for example 5 pps over 6s) still produce only 6 arrivals,
  ruling out a burst-rate limit.
- Packet-size sweep: first 6 packets arrive regardless of size; the cutoff is
  packet count, not MTU.
- Tunnel flood test: the client sends hundreds of KB through the tunnel
  interface, but the server receives no transport packets.
- Control test: DNS UDP to a different destination (`1.1.1.1`) succeeds
  normally, so local UDP forwarding works; the restriction is path-specific.

The path restriction is typically ISP/middlebox filtering of long-lived UDP/VPN
flows; verify by repeating the UDP flow test from another network/provider. No
server-side nftables/iptables rate-limit or quota rules were found in the
affected setup.

## Workarounds

1. **Use Xray over TCP 443** (already supported by the tower and Amnezia app):
   switch the protocol to Xray/VLESS + REALITY. TCP is not subject to the UDP
   6-packet flow quota.
2. **Use another TCP-based protocol** supported by Amnezia (OpenVPN/TCP,
   Shadowsocks, Cloak) if Xray is unavailable.
3. **Keep AmneziaWG and add a local UDP port-hopping relay** that rotates
   outbound source ports per packet so every packet starts a new flow. See
   [port hopping](port-hopping.md).

Note: some paths also restrict large uploads to a specific VPS IP on non-SSH
TCP/TLS flows. Test both download and upload paths when choosing a protocol or
fronting Xray with a CDN/Cloudflare Worker.

## Diagnostic steps

1. From the client, check handshake/traffic counters on the server.
2. Capture UDP on the server while sending test packets from one client source
   port; count arrivals per flow.
3. Repeat from another network (phone hotspot/other ISP) to distinguish
   client-path filtering from the server.
4. Check for server firewall/container port issues only after the flow-count
   behavior is known.
5. Prefer TCP 443/Xray or the port-hopping relay based on the result.

No private keys or passwords are needed in captures; only counts/sizes are
required for this diagnosis.
