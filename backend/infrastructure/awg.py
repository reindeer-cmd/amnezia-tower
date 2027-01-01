from __future__ import annotations
import base64, datetime, json, os, re, secrets, struct, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
from typing import Any
from . import core as _core
from . import bootstrap as _bootstrap
for _k, _v in vars(_core).items():
    if not _k.startswith("__"):
        globals()[_k] = _v


INSTALL_DOCKERFILE = """FROM amneziavpn/amneziawg-go:latest
RUN apk add --no-cache bash iproute2 iptables dumb-init
RUN mkdir -p /opt/amnezia
COPY start.sh /opt/amnezia/start.sh
RUN chmod +x /opt/amnezia/start.sh
ENTRYPOINT ["dumb-init", "/opt/amnezia/start.sh"]
CMD [""]
"""

INSTALL_START_TEMPLATE = """#!/bin/bash
set -e
# The AWG container is expected to use the bundled userspace Go daemon when the
# host has no AmneziaWG kernel module. Do NOT set WG_PROCESS_FOREGROUND=1 here:
# awg-quick starts amneziawg-go as a child and waits for it to daemonize; with
# foreground mode set, awg-quick blocks forever before configuring the address,
# routes, interface UP state and firewall rules.
export WG_QUICK_USERSPACE_IMPLEMENTATION=amneziawg-go
unset WG_PROCESS_FOREGROUND
mkdir -p /opt/amnezia/awg
chmod 700 /opt/amnezia/awg 2>/dev/null || true
chmod 600 /opt/amnezia/awg/awg0.conf /opt/amnezia/awg/wireguard_psk.key /opt/amnezia/awg/wireguard_server_public_key.key 2>/dev/null || true
awg-quick down /opt/amnezia/awg/awg0.conf 2>/dev/null || true
if [ -f /opt/amnezia/awg/awg0.conf ]; then awg-quick up /opt/amnezia/awg/awg0.conf; fi
iptables -A INPUT -i awg0 -j ACCEPT 2>/dev/null || true
iptables -A FORWARD -i awg0 -j ACCEPT 2>/dev/null || true
iptables -A OUTPUT -o awg0 -j ACCEPT 2>/dev/null || true
iptables -A FORWARD -i awg0 -o eth0 -s {subnet}/{prefix} -j ACCEPT 2>/dev/null || true
iptables -A FORWARD -m state --state ESTABLISHED,RELATED -j ACCEPT 2>/dev/null || true
iptables -t nat -A POSTROUTING -s {subnet}/{prefix} -o eth0 -j MASQUERADE 2>/dev/null || true
tail -f /dev/null
"""

def parse_awg_config(text: str) -> dict[str, Any]:
    interface: dict[str, str] = {}
    peers: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line == "[Interface]":
            section = "interface"
            current = interface
            continue
        if line == "[Peer]":
            section = "peer"
            current = {}
            peers.append(current)
            continue
        if "=" not in line or current is None:
            continue
        k, v = line.split("=", 1)
        current[k.strip()] = v.strip()
    return {"interface": interface, "peers": peers}

def render_awg_config(parsed: dict[str, Any]) -> str:
    lines = ["[Interface]"]
    iface = parsed.get("interface", {})
    remaining = [k for k in iface if k not in INTERFACE_ORDER]
    for key in INTERFACE_ORDER + remaining:
        if key in iface and str(iface[key]).strip() != "":
            lines.append(f"{key} = {iface[key]}")
    for peer in parsed.get("peers", []):
        lines.append("")
        lines.append("[Peer]")
        extra = [k for k in peer if k not in PEER_ORDER]
        for key in PEER_ORDER + extra:
            if key in peer and str(peer[key]).strip() != "":
                lines.append(f"{key} = {peer[key]}")
    return "\n".join(lines) + "\n"

def _ensure_server_public_key(server: dict[str, Any], detail: dict[str, Any]) -> str:
    pub = str(detail.get("server_public_key") or "").strip()
    if pub:
        return pub
    iface = detail.get("interface") or (detail.get("parsed") or {}).get("interface") or {}
    priv = str(iface.get("PrivateKey") or "").strip()
    if not priv:
        raise AppError("Server private key not found in AWG config")
    script = _header().format(container=_sh_quote(server["container"])) + f"""
printf '%s' {_sh_quote(priv)} | $SUDO docker exec -i "$C_NAME" awg pubkey
"""
    pub = _run_ssh(server, script, timeout=25).strip().splitlines()[-1].strip()
    if not pub:
        raise AppError("Failed to derive server public key")
    detail["server_public_key"] = pub
    return pub

def _escape_awk_for_marker(line: str) -> str:
    return line

def probe_server(db_path: str, server_id: int) -> dict[str, Any]:
    server = get_server(db_path, server_id)
    container = server["container"]
    script = _header().format(container=_sh_quote(container)) + r'''
printf '\n::SSH::\n'; echo OK
printf '\n::DOCKER::\n'; if command -v docker >/dev/null 2>&1; then $SUDO docker version --format '{{.Server.Version}}' 2>&1 || $SUDO docker --version 2>&1; else echo MISSING; fi
printf '\n::PS::\n'; $SUDO docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}' 2>&1 || true
printf '\n::CONFIG::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/awg0.conf 2>&1 || true
printf '\n::CLIENTS::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/clientsTable 2>&1 || true
printf '\n::PUBKEYFILE::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/wireguard_server_public_key.key 2>&1 || true
printf '\n::AWGSHOW::\n'; $SUDO docker exec "$C_NAME" awg show 2>&1 || true
printf '\n::END::\n'
'''
    try:
        out = _run_ssh(server, script, timeout=25)
    except AppError as exc:
        _save_probe(db_path, server_id, "error", exc.message)
        raise
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in out.splitlines():
        m = re.match(r"^::([A-Z]+)::$", line.strip())
        if m:
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = m.group(1)
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()

    docker_ver_raw = sections.get("DOCKER", "").strip()
    docker_ok = bool(docker_ver_raw) and docker_ver_raw != "MISSING" and "not found" not in docker_ver_raw.lower()
    containers: list[dict[str, str]] = []
    for line in sections.get("PS", "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            containers.append({
                "name": parts[0], "status": parts[1],
                "image": parts[2] if len(parts) > 2 else "",
                "ports": parts[3] if len(parts) > 3 else "",
            })
    names = [c["name"] for c in containers]
    container_exists = container in names
    config_raw = sections.get("CONFIG", "")
    if "No such container" in config_raw or "Error" in config_raw[:80] or "No such file" in config_raw:
        config_raw = ""
    parsed = parse_awg_config(config_raw) if config_raw else {"interface": {}, "peers": []}
    iface = parsed.get("interface", {})
    if not iface:
        container_exists = False

    pubkey = sections.get("PUBKEYFILE", "").strip()
    if not pubkey or "No such file" in pubkey or "Error" in pubkey[:80] or len(pubkey) > 100:
        pubkey = ""
    listen_port = int(iface.get("ListenPort") or 0) if iface.get("ListenPort", "").isdigit() else None
    subnet_addr, subnet_prefix = _subnet_info(iface.get("Address", ""))
    clients_table = _parse_clients_table(sections.get("CLIENTS", ""))
    name_by_key = {c["clientId"]: c["name"] for c in clients_table if c.get("clientId")}
    users: list[dict[str, Any]] = []
    for peer in parsed.get("peers", []):
        pk = peer.get("PublicKey", "")
        allowed = peer.get("AllowedIPs", "")
        ip = allowed.split("/")[0].split(",")[0].strip() if allowed else ""
        ct = next((c for c in clients_table if c["clientId"] == pk), None)
        users.append({
            "clientId": pk,
            "name": (ct or {}).get("name") or "",
            "allowed_ip": ip,
            "allowed_ips": allowed,
            "endpoint": peer.get("Endpoint") or None,
            "creationDate": (ct or {}).get("creationDate") or "",
            "dataReceived": (ct or {}).get("dataReceived") or "",
            "dataSent": (ct or {}).get("dataSent") or "",
        })

    status = "ok" if container_exists else ("no_docker" if not docker_ok else "no_container")
    error_msg = None
    if not container_exists:
        error_msg = "Docker not installed" if not docker_ok else f"Container '{container}' not found"
    _save_probe(
        db_path, server_id, status, error_msg, listen_port, pubkey or None,
        iface.get("Address") or None,
    )
    return {
        "ok": container_exists,
        "status": status,
        "error": error_msg,
        "docker_installed": docker_ok,
        "docker_version": docker_ver_raw,
        "containers": containers,
        "container": container,
        "container_exists": container_exists,
        "listen_port": listen_port,
        "server_public_key": pubkey,
        "subnet_address": subnet_addr if iface.get("Address") else None,
        "subnet_cidr": subnet_prefix if iface.get("Address") else None,
        "interface_public": {k: v for k, v in iface.items() if k not in ("PrivateKey",)},
        "users": users,
        "clients_table": clients_table,
        "raw_config": config_raw,
        "awg_show": sections.get("AWGSHOW", ""),
        "server": _server_public(server),
    }

def _default_awg_params() -> dict[str, str]:
    return {
        "Jc": "5", "Jmin": "10", "Jmax": "50",
        "S1": "12", "S2": "12", "S3": "12", "S4": "12",
        "H1": "1", "H2": "2", "H3": "3", "H4": "4",
        "HeaderProtectionKey": base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
        "RekeyAfterTime": "100-120", "RekeyTimeout": "3-7",
        "RejectAfterTime": "150-180", "KeepaliveTimeout": "5-15",
        "MaxHandshakeAttempts": "15-20",
        # Keep random trailers off for compatibility with older AmneziaWG 3.0
        # clients. Those clients accept exact-size handshake packets but drop
        # handshake responses extended with random trailers (AWG 3.1), which
        # leaves the app "connected" while no traffic can pass.
        "RandomTrailers": "off", "DisableCookies": "off",
    }


def preset_config_defaults() -> dict[str, Any]:
    """Preset-safe AWG defaults (no per-server secret keys)."""
    params = _default_awg_params()
    params.pop("HeaderProtectionKey", None)
    return {
        "port": 0,
        "subnet": "10.8.1.0/24",
        **params,
        "I1": "", "I2": "", "I3": "", "I4": "", "I5": "",
        "ContentPaddingAddition": "",
    }


def _resolve_awg_config(db_path: str, server_id: int, config: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(config, dict):
        return config
    return _service_get_config(db_path, int(server_id), "awg", preset_config_defaults())


def install_server(db_path: str, server_id: int, port: int | None = None,
                   subnet: str | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    server = get_server(db_path, server_id)
    container = server["container"]
    with _lock_for(server_id):
        # Probe first: if container exists, just report it.
        detail = probe_server(db_path, server_id)
        if detail.get("container_exists"):
            return detail
        cfg = _resolve_awg_config(db_path, server_id, config)
        configured_port = int(cfg.get("port") or 0)
        port = int(port or configured_port or server.get("detected_port") or 0) or (25000 + secrets.randbelow(30000))
        subnet = str(subnet or cfg.get("subnet") or "10.8.1.0/24")
        subnet_addr, prefix = _subnet_info(subnet)
        _bootstrap.ensure_docker(server)
        script = _header().format(container=_sh_quote(container)) + f'''
set -e
BUILD_DIR=$(mktemp -d)
cat > "$BUILD_DIR/start.sh" <<'STARTEOF'
{INSTALL_START_TEMPLATE.format(subnet=subnet_addr, prefix=prefix)}
STARTEOF
cat > "$BUILD_DIR/Dockerfile" <<'DOCKERFILEEOF'
{INSTALL_DOCKERFILE}
DOCKERFILEEOF
$SUDO docker build --pull -t amnezia-awg2:latest "$BUILD_DIR" >/tmp/amnezia-build.log 2>&1 || {{ cat /tmp/amnezia-build.log >&2; rm -rf "$BUILD_DIR"; exit 3; }}
rm -rf "$BUILD_DIR"
if $SUDO docker ps -a --format '{{{{.Names}}}}' | grep -qx "$C_NAME"; then
  $SUDO docker rm -f "$C_NAME" >/dev/null
fi
$SUDO docker run -d --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 --restart always --privileged \
  --cap-add=NET_ADMIN --cap-add=SYS_MODULE \
  -p {port}:{port}/udp -v /lib/modules:/lib/modules \
  --sysctl net.ipv4.conf.all.src_valid_mark=1 \
  --name "$C_NAME" amnezia-awg2:latest >/dev/null
$SUDO docker exec "$C_NAME" sh -c 'mkdir -p /opt/amnezia/awg'
echo "::INSTALLED::"
'''
        _run_ssh(server, script, timeout=180)
        # Generate server keys and config
        key_script = _header().format(container=_sh_quote(container)) + r'''
set -e
PRIV=$($SUDO docker exec "$C_NAME" awg genkey)
PUB=$(printf '%s' "$PRIV" | $SUDO docker exec -i "$C_NAME" awg pubkey)
PSK=$($SUDO docker exec "$C_NAME" awg genpsk)
printf 'PRIV=%s\nPUB=%s\nPSK=%s\n' "$PRIV" "$PUB" "$PSK"
'''
        out = _run_ssh(server, key_script, timeout=30)
        vals = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
        if not vals.get("PRIV") or not vals.get("PUB"):
            raise AppError("Failed to generate server keys")
        params = _default_awg_params()
        for key in AWG_PARAM_KEYS:
            value = cfg.get(key)
            if value not in (None, ""):
                params[key] = str(value)
        # HeaderProtectionKey is per-server and never shared through presets.
        params["HeaderProtectionKey"] = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
        iface = {
            "PrivateKey": vals["PRIV"],
            "Address": f"{subnet_addr}/{prefix}",
            "ListenPort": str(port),
            "MTU": "1280",
            **params,
        }
        config_text = render_awg_config({"interface": iface, "peers": []})
        pub_file = vals["PUB"] + "\n"
        psk_file = vals["PSK"] + "\n"
        write_script = _header().format(container=_sh_quote(container)) + f'''
$SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/awg/awg0.conf' <<'CFGEOF'
{config_text}CFGEOF
$SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/awg/wireguard_server_public_key.key' <<'PUBEOF'
{pub_file}PUBEOF
$SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/awg/wireguard_psk.key' <<'PSKEOF'
{psk_file}PSKEOF
$SUDO docker exec "$C_NAME" sh -c 'echo "[]" > /opt/amnezia/awg/clientsTable'
$SUDO docker exec "$C_NAME" sh -c 'chmod 700 /opt/amnezia/awg; chmod 600 /opt/amnezia/awg/awg0.conf /opt/amnezia/awg/wireguard_psk.key /opt/amnezia/awg/wireguard_server_public_key.key 2>/dev/null || true'
$SUDO docker restart "$C_NAME" >/dev/null
sleep 1
$SUDO docker exec "$C_NAME" awg show >/dev/null 2>&1 && echo RESTARTED_OK || true
'''
        _run_ssh(server, write_script, timeout=30)
        return probe_server(db_path, server_id)

def _next_client_ip(parsed: dict[str, Any], subnet: str) -> str:
    base, prefix = _subnet_info(subnet)
    if prefix != 24:
        # Fallback for non-/24: derive from first 3 octets.
        prefix = 24
    octets = base.split(".")
    if len(octets) != 4:
        base_prefix = "10.8.1"
    else:
        base_prefix = ".".join(octets[:3])
    used = set()
    for peer in parsed.get("peers", []):
        for part in peer.get("AllowedIPs", "").replace(" ", "").split(","):
            if part.endswith("/32"):
                ip = part[:-3]
                if ip.startswith(base_prefix + "."):
                    try:
                        used.add(int(ip.split(".")[-1]))
                    except ValueError:
                        pass
    # avoid server's own address (.0) and .255
    for last in range(1, 255):
        if last not in used:
            return f"{base_prefix}.{last}"
    raise AppError("No free client IP addresses in subnet")

def _generate_remote_keys(server: dict[str, Any]) -> tuple[str, str, str]:
    container = server["container"]
    script = _header().format(container=_sh_quote(container)) + r'''
set -e
PRIV=$($SUDO docker exec "$C_NAME" awg genkey)
PUB=$(printf '%s' "$PRIV" | $SUDO docker exec -i "$C_NAME" awg pubkey)
PSK=$($SUDO docker exec "$C_NAME" awg genpsk)
printf 'PRIV=%s\nPUB=%s\nPSK=%s\n' "$PRIV" "$PUB" "$PSK"
'''
    out = _run_ssh(server, script, timeout=25)
    vals = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    if not vals.get("PRIV") or not vals.get("PUB") or not vals.get("PSK"):
        raise AppError("Failed to generate client keys")
    return vals["PRIV"], vals["PUB"], vals["PSK"]

def _write_remote_awg(server: dict[str, Any], config_text: str, clients_table: list[dict[str, Any]]) -> None:
    container = server["container"]
    cfg_b64 = _b64(config_text)
    ct_b64 = _b64(_serialize_clients_table(clients_table))
    script = _header().format(container=_sh_quote(container)) + f'''
set -e
$SUDO docker exec "$C_NAME" cp /opt/amnezia/awg/awg0.conf /opt/amnezia/awg/awg0.conf.bak 2>/dev/null || true
printf '%s' '{cfg_b64}' | base64 -d | $SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/awg/awg0.conf'
printf '%s' '{ct_b64}' | base64 -d | $SUDO docker exec -i "$C_NAME" sh -c 'cat > /opt/amnezia/awg/clientsTable'
$SUDO docker exec "$C_NAME" sh -c 'chmod 700 /opt/amnezia/awg; chmod 600 /opt/amnezia/awg/awg0.conf 2>/dev/null || true'
if $SUDO docker exec "$C_NAME" bash -c 'awg syncconf awg0 <(awg-quick strip /opt/amnezia/awg/awg0.conf)' >/dev/null 2>&1; then
  echo SYNC_OK
else
  $SUDO docker restart "$C_NAME" >/dev/null
  echo RESTARTED
fi
'''
    _run_ssh(server, script, timeout=35)

def apply_server_config(db_path: str, server_id: int, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply resolved AWG config to an existing server, preserving keys and clients."""
    server = get_server(db_path, server_id)
    container = server["container"]
    with _lock_for(server_id):
        detail = probe_server(db_path, server_id)
        if not detail.get("container_exists"):
            return install_server(db_path, server_id, config=config)
        cfg = _resolve_awg_config(db_path, server_id, config)
        parsed = detail.get("parsed") or parse_awg_config(detail.get("raw_config") or "")
        iface = parsed.get("interface") or {}
        if not iface:
            raise AppError("AWG config is not available")
        old_port = str(iface.get("ListenPort") or "")
        configured_port = int(cfg.get("port") or 0)
        new_port = configured_port or int(old_port or detail.get("listen_port") or 0)
        if not (1 <= new_port <= 65535):
            raise AppError("Invalid AWG listen port")
        subnet = str(cfg.get("subnet") or iface.get("Address") or "10.8.1.0/24")
        subnet_addr, prefix = _subnet_info(subnet)
        new_addr = f"{subnet_addr}/{prefix}"
        old_addr = str(iface.get("Address") or "")
        for key in AWG_PARAM_KEYS:
            if key == "HeaderProtectionKey":
                continue
            value = cfg.get(key)
            if value not in (None, ""):
                iface[key] = str(value)
            elif key in ("I1", "I2", "I3", "I4", "I5", "ContentPaddingAddition"):
                iface.pop(key, None)
        iface["ListenPort"] = str(new_port)
        iface["Address"] = new_addr
        iface["MTU"] = "1280"
        config_text = render_awg_config(parsed)
        clients = detail.get("clients_table") or []
        port_changed = str(new_port) != old_port
        subnet_changed = new_addr != old_addr
        if not port_changed and not subnet_changed:
            _write_remote_awg(server, config_text, clients)
            _run_ssh(
                server,
                _header().format(container=_sh_quote(container))
                + '$SUDO docker exec "$C_NAME" ip link set dev awg0 mtu 1280 up >/dev/null 2>&1 || true\n',
                timeout=20,
            )
            return probe_server(db_path, server_id)
        _bootstrap.ensure_docker(server)
        cfg_b64 = _b64(config_text)
        ct_b64 = _b64(_serialize_clients_table(clients))
        start_template = INSTALL_START_TEMPLATE.format(subnet=subnet_addr, prefix=prefix)
        script = _header().format(container=_sh_quote(container)) + f'''
set -e
TMP=$(mktemp -d)
mkdir -p "$TMP/awg" "$TMP/build"
$SUDO docker cp "$C_NAME":/opt/amnezia/awg/. "$TMP/awg/"
printf '%s' '{cfg_b64}' | base64 -d > "$TMP/awg/awg0.conf"
printf '%s' '{ct_b64}' | base64 -d > "$TMP/awg/clientsTable"
cat > "$TMP/build/start.sh" <<'STARTEOF'
{start_template}
STARTEOF
cat > "$TMP/build/Dockerfile" <<'DOCKERFILEEOF'
{INSTALL_DOCKERFILE}
DOCKERFILEEOF
$SUDO docker build -t amnezia-awg2:latest "$TMP/build" >/tmp/amnezia-build.log 2>&1 || {{ cat /tmp/amnezia-build.log >&2; rm -rf "$TMP"; exit 3; }}
$SUDO docker rm -f "$C_NAME" >/dev/null 2>&1 || true
$SUDO docker run -d --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 --restart always --privileged \\
  --cap-add=NET_ADMIN --cap-add=SYS_MODULE \\
  -p {new_port}:{new_port}/udp -v /lib/modules:/lib/modules \\
  --sysctl net.ipv4.conf.all.src_valid_mark=1 \\
  --name "$C_NAME" amnezia-awg2:latest >/dev/null
$SUDO docker exec "$C_NAME" sh -c 'mkdir -p /opt/amnezia/awg'
$SUDO docker cp "$TMP/awg/." "$C_NAME":/opt/amnezia/awg/
$SUDO docker exec "$C_NAME" sh -c 'chmod 700 /opt/amnezia/awg; chmod 600 /opt/amnezia/awg/awg0.conf /opt/amnezia/awg/wireguard_psk.key /opt/amnezia/awg/wireguard_server_public_key.key 2>/dev/null || true'
$SUDO docker restart "$C_NAME" >/dev/null
rm -rf "$TMP"
sleep 1
echo APPLIED
'''
        _run_ssh(server, script, timeout=180)
        return probe_server(db_path, server_id)


def _read_remote_state(server: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str, str]:
    """Return parsed awg config, clientsTable list, server pubkey, raw clients json."""
    detail = probe_server_from_server(server)
    if not detail.get("container_exists"):
        raise AppError(detail.get("error") or "AWG container not found")
    raw_config = detail.get("raw_config") or ""
    parsed = parse_awg_config(raw_config)
    clients = detail.get("clients_table") or []
    pubkey = detail.get("server_public_key") or ""
    if not pubkey:
        # derive from private key via container
        script = _header().format(container=_sh_quote(server["container"])) + r'''
PRIV=$($SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/wireguard_server_private_key.key 2>/dev/null || true)
if [ -z "$PRIV" ]; then
  PRIV=$(awk -F' = ' '/^PrivateKey = /{print $2; exit}' <<< "$($SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/awg0.conf)")
fi
printf '%s' "$PRIV" | $SUDO docker exec -i "$C_NAME" awg pubkey 2>/dev/null || true
'''
        try:
            pubkey = _run_ssh(server, script, timeout=25).strip().splitlines()[-1].strip()
        except Exception:
            pubkey = ""
    return parsed, clients, pubkey, raw_config

def probe_server_from_server(server: dict[str, Any]) -> dict[str, Any]:
    """Like probe_server but without needing DB."""
    container = server["container"]
    script = _header().format(container=_sh_quote(container)) + r'''
printf '\n::DOCKER::\n'; if command -v docker >/dev/null 2>&1; then $SUDO docker version --format '{{.Server.Version}}' 2>&1 || $SUDO docker --version 2>&1; else echo MISSING; fi
printf '\n::PS::\n'; $SUDO docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}' 2>&1 || true
printf '\n::CONFIG::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/awg0.conf 2>&1 || true
printf '\n::CLIENTS::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/clientsTable 2>&1 || true
printf '\n::PUBKEYFILE::\n'; $SUDO docker exec "$C_NAME" cat /opt/amnezia/awg/wireguard_server_public_key.key 2>&1 || true
printf '\n::END::\n'
'''
    out = _run_ssh(server, script, timeout=25)
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in out.splitlines():
        m = re.match(r"^::([A-Z]+)::$", line.strip())
        if m:
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = m.group(1)
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    docker_raw = sections.get("DOCKER", "").strip()
    docker_ok = bool(docker_raw) and docker_raw != "MISSING" and "not found" not in docker_raw.lower()
    containers = []
    for line in sections.get("PS", "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            containers.append({"name": parts[0], "status": parts[1],
                               "image": parts[2] if len(parts) > 2 else "",
                               "ports": parts[3] if len(parts) > 3 else ""})
    cfg_raw = sections.get("CONFIG", "")
    if "No such container" in cfg_raw or "No such file" in cfg_raw or "Error response" in cfg_raw:
        cfg_raw = ""
    parsed = parse_awg_config(cfg_raw) if cfg_raw else {"interface": {}, "peers": []}
    exists = bool(parsed.get("interface"))
    pubkey = sections.get("PUBKEYFILE", "").strip()
    if "No such file" in pubkey or "Error" in pubkey[:80] or len(pubkey) > 100:
        pubkey = ""
    iface = parsed.get("interface", {})
    return {
        "ok": exists,
        "status": "ok" if exists else ("no_docker" if not docker_ok else "no_container"),
        "error": None if exists else ("Docker not installed" if not docker_ok else f"Container '{container}' not found"),
        "docker_installed": docker_ok,
        "containers": containers,
        "container": container,
        "container_exists": exists,
        "listen_port": int(iface["ListenPort"]) if str(iface.get("ListenPort", "")).isdigit() else None,
        "server_public_key": pubkey,
        "subnet_address": _subnet_info(iface.get("Address", ""))[0] if iface.get("Address") else None,
        "subnet_cidr": _subnet_info(iface.get("Address", ""))[1] if iface.get("Address") else None,
        "interface": iface,
        "parsed": parsed,
        "clients_table": _parse_clients_table(sections.get("CLIENTS", "")),
        "raw_config": cfg_raw,
    }

def _endpoint_for_client(server: dict[str, Any], detail: dict[str, Any]) -> tuple[str, int]:
    host = server.get("client_endpoint_host") or server["ssh_host"]
    port = server.get("client_endpoint_port") or detail.get("listen_port") or server.get("detected_port") or 0
    if not port:
        raise AppError("Could not determine AWG port")
    return str(host), int(port)

def _awg_param_values(iface: dict[str, str]) -> dict[str, str]:
    return {k: str(iface[k]) for k in AWG_PARAM_KEYS if str(iface.get(k, "")).strip() != ""}

def _client_native_config(server: dict[str, Any], detail: dict[str, Any], client_ip: str,
                          private_key: str, public_key: str, psk: str, server_public_key: str) -> str:
    iface = detail.get("interface") or detail.get("parsed", {}).get("interface", {})
    endpoint_host, endpoint_port = _endpoint_for_client(server, detail)
    dns = str(server.get("client_dns") or "1.1.1.1, 8.8.8.8")
    lines = [
        "[Interface]",
        f"Address = {client_ip}/32",
        f"DNS = {dns}",
        "MTU = 1280",
        f"PrivateKey = {private_key}",
    ]
    for key in ["Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4",
                "HeaderProtectionKey", "ContentPaddingAddition", "RekeyAfterTime",
                "RekeyTimeout", "RejectAfterTime", "KeepaliveTimeout",
                "MaxHandshakeAttempts", "RandomTrailers", "DisableCookies"]:
        if str(iface.get(key, "")).strip() != "":
            lines.append(f"{key} = {iface[key]}")
    lines += [
        "",
        "[Peer]",
        f"PublicKey = {server_public_key}",
        f"PresharedKey = {psk}",
        # The remote AWG server is IPv4-only; routing ::/0 would blackhole IPv6
        # connections on Android devices. Keep client routing IPv4-only.
        "AllowedIPs = 0.0.0.0/0",
        f"Endpoint = {endpoint_host}:{endpoint_port}",
        # A single keepalive value works with both older AmneziaWG clients
        # (which do not parse range values) and current AWG 3.1 clients.
        "PersistentKeepalive = 25",
    ]
    return "\n".join(lines) + "\n"

def _amnezia_client_config(server: dict[str, Any], detail: dict[str, Any], client: dict[str, Any]) -> dict[str, Any]:
    iface = detail.get("interface") or detail.get("parsed", {}).get("interface", {})
    endpoint_host, endpoint_port = _endpoint_for_client(server, detail)
    private_key = client["private_key"]
    public_key = client["client_id"]
    psk = client["psk"]
    server_pub = detail.get("server_public_key") or ""
    if not server_pub:
        raise AppError("Server public key not found")
    client_ip = client["allowed_ip"]
    native = _client_native_config(server, detail, client_ip, private_key, public_key, psk, server_pub)
    dns = str(server.get("client_dns") or "1.1.1.1, 8.8.8.8")
    dns_parts = [x.strip() for x in dns.split(",") if x.strip()]
    dns1 = dns_parts[0] if dns_parts else "1.1.1.1"
    dns2 = dns_parts[1] if len(dns_parts) > 1 else ""
    client_json: dict[str, Any] = {
        "allowed_ips": ["0.0.0.0/0"],
        "clientId": public_key,
        "client_ip": client_ip,
        "client_priv_key": private_key,
        "client_pub_key": public_key,
        "config": native,
        "hostName": endpoint_host,
        "mtu": "1280",
        "persistent_keep_alive": "25",
        "port": endpoint_port,
        "psk_key": psk,
        "server_pub_key": server_pub,
    }
    for key in AWG_PARAM_KEYS:
        if str(iface.get(key, "")).strip() != "":
            client_json[key] = str(iface[key])
    awg_server_json: dict[str, Any] = {
        "port": str(iface.get("ListenPort") or detail.get("listen_port") or 0),
        "transport_proto": "udp",
        "protocol_version": "3.1",
        "subnet_address": detail.get("subnet_address") or "10.8.1.0",
        "last_config": json.dumps(client_json, separators=(",", ":")),
    }
    for key in AWG_PARAM_KEYS:
        if str(iface.get(key, "")).strip() != "":
            awg_server_json[key] = str(iface[key])
    server_json: dict[str, Any] = {
        "format_version": 1,
        "description": server.get("name") or server.get("ssh_host"),
        "hostName": server.get("ssh_host"),
        "containers": [
            {"container": server.get("container") or "amnezia-awg2", "awg": awg_server_json}
        ],
        "defaultContainer": server.get("container") or "amnezia-awg2",
        "dns1": dns1,
    }
    if dns2:
        server_json["dns2"] = dns2
    compressed = _qcompress(json.dumps(server_json, separators=(",", ":")).encode("utf-8"))
    vpn_url = "vpn://" + base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")
    qrs = _qr_payload_svgs(compressed)
    return {
        "native_config": native,
        "vpn_url": vpn_url,
        "qr_svg": qrs[0] if qrs else None,
        "qr_svgs": qrs,
        "endpoint_host": endpoint_host,
        "endpoint_port": endpoint_port,
        "server_public_key": server_pub,
        "client_ip": client_ip,
        "dns": dns,
    }
