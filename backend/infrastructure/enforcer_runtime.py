#!/usr/bin/env python3
"""Standalone server-side panel-user policy enforcer for Amnezia Tower.

Installed on each managed server at /opt/amnezia-tower/user-enforcer.py and
run by a systemd timer. It only manages accounts listed in the policy file
pushed by the tower panel, and enforces disabled / expiry / AWG data-limit
rules locally even while the tower panel is offline.
"""
from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import subprocess
import sys
import time

POLICY_PATH = "/opt/amnezia-tower/users.json"
STATE_PATH = "/opt/amnezia-tower/enforcer-state.json"
LOCK_PATH = "/opt/amnezia-tower/enforcer.lock"
APP_ID = "amnezia-tower"


def _docker(args, input_text=None, timeout=30):
    proc = subprocess.run(
        ["docker"] + list(args),
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _container_file(container, path):
    rc, out, _err = _docker(["exec", container, "cat", path])
    return out if rc == 0 else ""


def _write_container_file(container, path, content, mode=None):
    rc, _out, err = _docker(["exec", "-i", container, "sh", "-c", "cat > " + path], input_text=content)
    if rc != 0:
        raise RuntimeError("write %s in %s failed: %s" % (path, container, err.strip()[:200]))
    if mode:
        _docker(["exec", container, "chmod", str(mode), path])


def _parse_marked_table(text):
    try:
        raw = json.loads(text) if (text or "").strip() else []
    except Exception:
        return []
    if isinstance(raw, list):
        return [copy.deepcopy(x) for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        items = []
        for cid, user in raw.items():
            if isinstance(user, dict):
                items.append({"clientId": str(cid), "userData": copy.deepcopy(user)})
        return items
    return []


def _table_cid(item):
    return str(item.get("clientId") or item.get("client_id") or "")


def _table_name(item):
    user = item.get("userData") if isinstance(item.get("userData"), dict) else item
    return str(user.get("clientName") or user.get("name") or "")


def _table_set_name(item, name):
    user = item.get("userData")
    if isinstance(user, dict):
        if str(user.get("clientName") or "") != name:
            user["clientName"] = name
            return True
        return False
    if str(item.get("clientName") or item.get("name") or "") != name:
        item["clientName"] = name
        return True
    return False


def clients_table_remove(text, cid):
    items = _parse_marked_table(text)
    out = [x for x in items if _table_cid(x) != cid]
    if len(out) == len(items):
        return text, False
    return json.dumps(out, indent=4), True


def clients_table_ensure(text, cid, name, allowed_ips=""):
    items = _parse_marked_table(text)
    target = next((x for x in items if _table_cid(x) == cid), None)
    if target is not None:
        changed = _table_set_name(target, name)
        if allowed_ips:
            user = target.get("userData")
            if isinstance(user, dict) and user.get("allowed_ips") != allowed_ips:
                user["allowed_ips"] = allowed_ips
                changed = True
        return (json.dumps(items, indent=4), True) if changed else (text, False)
    user = {"clientName": name}
    if allowed_ips:
        user["allowed_ips"] = allowed_ips
    user["creationDate"] = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime())
    items.append({"clientId": cid, "userData": user})
    return json.dumps(items, indent=4), True


def _split_awg_config(text):
    header = []
    blocks = []
    current = None
    for line in (text or "").splitlines():
        if line.strip().lower() == "[peer]":
            if current is not None:
                blocks.append(current)
            current = [line]
        elif current is None:
            header.append(line)
        else:
            current.append(line)
    if current is not None:
        blocks.append(current)
    return header, blocks


def _block_public_key(block):
    for line in block:
        m = re.match(r"^\s*PublicKey\s*=\s*(\S+)", line, re.IGNORECASE)
        if m:
            return m.group(1)
    return ""


def _join_awg_config(header, blocks):
    parts = []
    head = "\n".join(header).rstrip()
    if head:
        parts.append(head)
    for block in blocks:
        b = "\n".join(block).rstrip()
        if b:
            parts.append(b)
    return "\n\n".join(parts) + "\n"


def awg_remove_peer(config_text, cid):
    header, blocks = _split_awg_config(config_text)
    out = [b for b in blocks if _block_public_key(b) != cid]
    if len(out) == len(blocks):
        return config_text, False
    return _join_awg_config(header, out), True


def awg_ensure_peer(config_text, cid, psk, allowed_ip):
    header, blocks = _split_awg_config(config_text)
    if not str(allowed_ip or "").strip():
        return config_text, False
    allowed = str(allowed_ip).strip()
    if "/" not in allowed:
        allowed += "/32"
    target = next((b for b in blocks if _block_public_key(b) == cid), None)
    if target is not None:
        changed = False
        block_text = "\n".join(target)
        if psk and not re.search(r"(?im)^\s*PresharedKey\s*=", block_text):
            target.append("PresharedKey = " + psk)
            changed = True
        if not re.search(r"(?im)^\s*AllowedIPs\s*=", block_text):
            target.append("AllowedIPs = " + allowed)
            changed = True
        return (_join_awg_config(header, blocks), True) if changed else (config_text, False)
    block = ["[Peer]", "PublicKey = " + cid]
    if psk:
        block.append("PresharedKey = " + psk)
    block.append("AllowedIPs = " + allowed)
    blocks.append(block)
    return _join_awg_config(header, blocks), True


def _xray_inbounds(cfg):
    inbounds = cfg.get("inbounds") if isinstance(cfg, dict) else None
    return inbounds if isinstance(inbounds, list) else []


def _xray_default_flow(cfg):
    for ib in _xray_inbounds(cfg):
        if not isinstance(ib, dict):
            continue
        settings = ib.get("settings")
        clients = settings.get("clients") if isinstance(settings, dict) else None
        if isinstance(clients, list):
            for client in clients:
                if isinstance(client, dict) and client.get("flow"):
                    return str(client["flow"])
        stream = ib.get("streamSettings") if isinstance(ib.get("streamSettings"), dict) else {}
        if str(stream.get("security") or "") == "reality":
            return "xtls-rprx-vision"
    return ""


def xray_remove_client(cfg, table_text, cid):
    cfg_out = copy.deepcopy(cfg)
    changed = False
    for ib in _xray_inbounds(cfg_out):
        if not isinstance(ib, dict):
            continue
        settings = ib.get("settings")
        clients = settings.get("clients") if isinstance(settings, dict) else None
        if not isinstance(clients, list):
            continue
        filtered = [c for c in clients if not (isinstance(c, dict) and str(c.get("id") or "") == cid)]
        if len(filtered) != len(clients):
            settings["clients"] = filtered
            changed = True
    new_table, table_changed = clients_table_remove(table_text, cid)
    return cfg_out, new_table, bool(changed or table_changed)


def xray_ensure_client(cfg, table_text, cid, name):
    cfg_out = copy.deepcopy(cfg)
    changed = False
    present = False
    for ib in _xray_inbounds(cfg_out):
        if not isinstance(ib, dict):
            continue
        settings = ib.get("settings")
        if not isinstance(settings, dict):
            continue
        clients = settings.get("clients")
        if not isinstance(clients, list):
            clients = []
            settings["clients"] = clients
        if any(isinstance(c, dict) and str(c.get("id") or "") == cid for c in clients):
            present = True
            break
    if not present:
        flow = _xray_default_flow(cfg_out)
        for ib in _xray_inbounds(cfg_out):
            if not isinstance(ib, dict) or ib.get("protocol") != "vless":
                continue
            settings = ib.setdefault("settings", {})
            clients = settings.get("clients")
            if not isinstance(clients, list):
                clients = []
                settings["clients"] = clients
            client = {"id": cid}
            if flow:
                client["flow"] = flow
            clients.append(client)
            changed = True
            break
    new_table, table_changed = clients_table_ensure(table_text, cid, name)
    return cfg_out, new_table, bool(changed or table_changed)


def awg_usage_for_client(dump_text, cid):
    total = 0
    for raw in (dump_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            parts = line.split()
        if len(parts) < 9 or len(parts) > 9:
            continue
        if str(parts[1]) != cid:
            continue
        try:
            total += int(parts[6]) + int(parts[7])
        except (TypeError, ValueError):
            pass
    return total


def evaluate_block(user, usage, now=None):
    now = int(now if now is not None else time.time())
    if not int(user.get("enabled", 1)):
        return "disabled"
    exp = user.get("expires_at")
    if exp:
        try:
            if int(exp) <= now:
                return "expired"
        except (TypeError, ValueError):
            pass
    limit = int(user.get("data_limit_bytes") or 0)
    if limit > 0 and int(usage or 0) >= limit:
        return "data_limit"
    return None


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else default
    except Exception:
        return default


def _awg_states(policy):
    names = set()
    defaults = policy.get("awg_container") or "amnezia-awg2"
    for user in policy.get("users") or []:
        awg = (user.get("services") or {}).get("awg")
        if isinstance(awg, dict):
            names.add(str(awg.get("container") or defaults))
    return names


def _xray_states(policy):
    names = set()
    defaults = policy.get("xray_container") or "amnezia-xray"
    for user in policy.get("users") or []:
        xray = (user.get("services") or {}).get("xray")
        if isinstance(xray, dict):
            names.add(str(xray.get("container") or defaults))
    return names


def enforce_policy(policy, state=None, now=None):
    now = int(now if now is not None else time.time())
    state = copy.deepcopy(state) if isinstance(state, dict) else {}
    prev_users = state.get("users") if isinstance(state.get("users"), dict) else {}
    users_out = {}
    errors = []

    awg_runtime = {}
    for container in _awg_states(policy):
        try:
            rc, dump, _err = _docker(["exec", container, "awg", "show", "all", "dump"])
            dump_text = dump if rc == 0 else ""
            awg_runtime[container] = {
                "dump": dump_text,
                "config": _container_file(container, "/opt/amnezia/awg/awg0.conf"),
                "table": _container_file(container, "/opt/amnezia/awg/clientsTable"),
                "cfg_changed": False,
                "table_changed": False,
            }
        except Exception as exc:
            errors.append("awg %s: %s" % (container, exc))

    xray_runtime = {}
    for container in _xray_states(policy):
        try:
            cfg_text = _container_file(container, "/opt/amnezia/xray/server.json")
            cfg = json.loads(cfg_text) if cfg_text.strip() else {}
            xray_runtime[container] = {
                "cfg": cfg,
                "table": _container_file(container, "/opt/amnezia/xray/clientsTable"),
                "cfg_changed": False,
                "table_changed": False,
            }
        except Exception as exc:
            errors.append("xray %s: %s" % (container, exc))

    for user in policy.get("users") or []:
        uid = str(user.get("id") or "")
        if not uid:
            continue
        services = user.get("services") if isinstance(user.get("services"), dict) else {}
        awg = services.get("awg") if isinstance(services.get("awg"), dict) else None
        xray = services.get("xray") if isinstance(services.get("xray"), dict) else None
        usage = 0
        usage_base = 0
        raw_usage = 0
        if awg:
            prev = prev_users.get(uid) if isinstance(prev_users.get(uid), dict) else {}
            prev_base = int(prev.get("usage_base") or 0)
            prev_raw = int(prev.get("raw_usage") or 0)
            container = str(awg.get("container") or policy.get("awg_container") or "amnezia-awg2")
            runtime = awg_runtime.get(container)
            cid = str(awg.get("client_id") or "")
            current_raw = awg_usage_for_client(runtime["dump"], cid) if (runtime and cid) else 0
            if current_raw > 0:
                usage_base = prev_base + prev_raw if (prev_raw > 0 and current_raw < prev_raw) else prev_base
                raw_usage = current_raw
            else:
                usage_base = prev_base + prev_raw
                raw_usage = 0
            usage = usage_base + raw_usage
        blocked = evaluate_block(user, usage, now)
        name = str(user.get("name") or "panel-user")
        active = blocked is None
        service_state = {}
        try:
            if awg:
                container = str(awg.get("container") or policy.get("awg_container") or "amnezia-awg2")
                runtime = awg_runtime.get(container)
                cid = str(awg.get("client_id") or "")
                if runtime and cid:
                    if blocked:
                        new_cfg, changed = awg_remove_peer(runtime["config"], cid)
                        if changed:
                            runtime["config"] = new_cfg
                            runtime["cfg_changed"] = True
                        new_tbl, changed_tbl = clients_table_remove(runtime["table"], cid)
                        if changed_tbl:
                            runtime["table"] = new_tbl
                            runtime["table_changed"] = True
                    else:
                        new_cfg, changed = awg_ensure_peer(
                            runtime["config"], cid, str(awg.get("psk") or ""),
                            str(awg.get("allowed_ip") or ""),
                        )
                        if changed:
                            runtime["config"] = new_cfg
                            runtime["cfg_changed"] = True
                        new_tbl, changed_tbl = clients_table_ensure(
                            runtime["table"], cid, name, str(awg.get("allowed_ip") or ""),
                        )
                        if changed_tbl:
                            runtime["table"] = new_tbl
                            runtime["table_changed"] = True
                    service_state["awg"] = {"client_id": cid, "active": active}
            if xray:
                container = str(xray.get("container") or policy.get("xray_container") or "amnezia-xray")
                runtime = xray_runtime.get(container)
                cid = str(xray.get("client_id") or "")
                if runtime and cid:
                    if blocked:
                        new_cfg, new_tbl, changed = xray_remove_client(runtime["cfg"], runtime["table"], cid)
                    else:
                        new_cfg, new_tbl, changed = xray_ensure_client(runtime["cfg"], runtime["table"], cid, name)
                    if changed:
                        runtime["cfg"] = new_cfg
                        runtime["table"] = new_tbl
                        runtime["cfg_changed"] = True
                        runtime["table_changed"] = True
                    service_state["xray"] = {"client_id": cid, "active": active}
        except Exception as exc:
            errors.append("user %s: %s" % (uid, exc))
        users_out[uid] = {
            "id": user.get("id"),
            "name": name,
            "active": active,
            "blocked_reason": blocked,
            "used_bytes": usage,
            "usage_base": usage_base,
            "raw_usage": raw_usage,
            "updated_at": now,
            "services": service_state,
        }

    for container, runtime in awg_runtime.items():
        if runtime["cfg_changed"] or runtime["table_changed"]:
            try:
                if runtime["table_changed"]:
                    _write_container_file(container, "/opt/amnezia/awg/clientsTable", runtime["table"])
                if runtime["cfg_changed"]:
                    _write_container_file(container, "/opt/amnezia/awg/awg0.conf", runtime["config"], mode="600")
                rc, _out, _err = _docker([
                    "exec", container, "bash", "-c",
                    "awg syncconf awg0 <(awg-quick strip /opt/amnezia/awg/awg0.conf)",
                ])
                if rc != 0:
                    _docker(["restart", container])
            except Exception as exc:
                errors.append("apply awg %s: %s" % (container, exc))

    for container, runtime in xray_runtime.items():
        if runtime["cfg_changed"] or runtime["table_changed"]:
            try:
                if runtime["cfg_changed"]:
                    _write_container_file(container, "/opt/amnezia/xray/server.json",
                                          json.dumps(runtime["cfg"], indent=4), mode="600")
                if runtime["table_changed"]:
                    _write_container_file(container, "/opt/amnezia/xray/clientsTable", runtime["table"])
                _docker(["restart", container])
            except Exception as exc:
                errors.append("apply xray %s: %s" % (container, exc))

    state.update({
        "app_id": APP_ID,
        "server_id": policy.get("server_id"),
        "updated_at": now,
        "errors": errors[-20:],
        "users": users_out,
    })
    return state


def save_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def main():
    policy_path = os.environ.get("TOWER_POLICY_PATH", POLICY_PATH)
    state_path = os.environ.get("TOWER_STATE_PATH", STATE_PATH)
    lock_path = os.environ.get("TOWER_LOCK_PATH", LOCK_PATH)
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "w", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        policy = _load_json(policy_path, {})
        if not policy or policy.get("app_id") != APP_ID:
            return 0
        state = _load_json(state_path, {})
        new_state = enforce_policy(policy, state)
        save_state(state_path, new_state)
        return 0


if __name__ == "__main__":
    sys.exit(main())
