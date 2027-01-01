<script setup lang="ts">
import { computed, reactive } from "vue";
import { useWorkspaceStore } from "../../application/stores/workspace";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import { shortKey } from "../../domain/format";
import AppIcon from "./AppIcon.vue";

const ws = useWorkspaceStore();
const jobs = useJobsStore();
const ui = useUiStore();
const newName = reactive({ value: "" });

const detail = computed<any>(() => ws.detail || {});
const server = computed<any>(() => detail.value.server || {});
const xray = computed<any>(() => detail.value.xray || {});
const cf = computed<any>(() => (ws.services as any)?.services?.cloudflare?.config || {});
const protocol = computed(() => ws.protocol);
const isXray = computed(() => protocol.value === "xray");
const awgUsers = computed(() => detail.value.users || []);
const xrayUsers = computed(() => xray.value.users || []);
const currentUsers = computed(() => (isXray.value ? xrayUsers.value : awgUsers.value));
const svcLock = computed(() => {
  const sid = ws.serverId;
  if (sid == null) return null;
  return jobs.activeJobFor("service", `${sid}:${protocol.value}`) || jobs.activeJobFor("server", sid);
});
const available = computed(() => (isXray.value ? !!(xray.value.container_exists && xray.value.ok) : !!detail.value.container_exists));
const cfOn = computed(() => !!(cf.value.enabled && cf.value.config_ready));
const endpointHost = computed(() => server.value.client_endpoint_host || server.value.ssh_host || "—");
const endpointPort = computed(() => server.value.client_endpoint_port || detail.value.listen_port || server.value.detected_port || "—");
const xHost = computed(() => (cfOn.value ? cf.value.worker_host : xray.value.endpoint_host || server.value.xray_client_endpoint_host || server.value.ssh_host || "—"));
const xPort = computed(() => (cfOn.value ? 443 : xray.value.endpoint_port || xray.value.port || server.value.xray_client_endpoint_port || "—"));
const iface = computed(() => detail.value.interface_public || {});
const params = computed(() => {
  const keys = ["Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4", "RandomTrailers", "DisableCookies", "RekeyAfterTime", "KeepaliveTimeout"];
  return keys.filter((k) => iface.value[k] !== undefined && iface.value[k] !== "").map((k) => `${k}=${iface.value[k]}`);
});
const loading = computed(() => !!svcLock.value);

function lockForConfig(u: any) {
  if (ws.serverId == null) return null;
  return jobs.activeJobFor("config", `${ws.serverId}:${protocol.value}:${u.clientId}`);
}
function rowDisabled(u: any) {
  return !!svcLock.value || !!lockForConfig(u);
}
function setProtocol(p: "awg" | "xray") {
  ws.protocol = p;
}
async function createUser() {
  const name = newName.value.trim();
  if (!name || ws.serverId == null) return;
  newName.value = "";
  try {
    ui.toast(`${isXray.value ? "Xray" : "AmneziaWG"} user creation started`);
    await ws.rawUserCreate(name, protocol.value);
    ui.toast(`${isXray.value ? "Xray" : "AmneziaWG"} user created`);
  } catch (err: any) {
    ui.toast("Create user failed: " + (err?.message || err), "err");
  }
}
async function configUser(u: any) {
  try {
    await ws.rawUserConfig(u.clientId, protocol.value);
  } catch (err: any) {
    ui.toast("Config failed: " + (err?.message || err), "err");
  }
}
async function resetUser(u: any) {
  const label = u.name || u.allowed_ip || u.clientId;
  const msg = isXray.value
    ? `Generate a new UUID for "${label}"? The old config stops working.`
    : `Generate new keys for "${label}"? The old device config stops working.`;
  if (!confirm(msg)) return;
  try {
    await ws.rawUserReset(u.clientId, protocol.value);
    ui.toast(isXray.value ? "New UUID generated" : "New keys generated");
  } catch (err: any) {
    ui.toast("Reset failed: " + (err?.message || err), "err");
  }
}
async function renameUser(u: any) {
  const next = prompt(`New name for ${u.name || u.allowed_ip || u.clientId}`, u.name || "");
  if (!next || !next.trim()) return;
  try {
    await ws.rawUserRename(u.clientId, protocol.value, next.trim());
    ui.toast("User renamed");
  } catch (err: any) {
    ui.toast("Rename failed: " + (err?.message || err), "err");
  }
}
async function deleteUser(u: any) {
  if (!confirm(`Delete user "${u.name || u.allowed_ip || u.clientId}" from the server?`)) return;
  try {
    await ws.rawUserDelete(u.clientId, protocol.value);
    ui.toast("User deleted");
  } catch (err: any) {
    ui.toast("Delete failed: " + (err?.message || err), "err");
  }
}
</script>

<template>
  <div class="users-tab">
    <article class="card detail-card">
      <div class="summary-head">
        <div>
          <h3>{{ server.name || "Server" }}</h3>
          <div class="server-host mono">{{ server.ssh_user }}@{{ server.ssh_host }}:{{ server.ssh_port }}</div>
        </div>
        <div class="summary-head-actions">
          <span class="proto-badge"><span class="proto-label">AWG</span><span class="badge" :class="detail.status === 'ok' ? 'online' : 'offline'">{{ detail.status === "ok" ? "Healthy" : (detail.status || "Unknown") }}</span></span>
          <span class="proto-badge"><span class="proto-label">Xray</span><span class="badge" :class="xray.ok ? 'online' : 'offline'">{{ xray.ok ? "Healthy" : (xray.status || "Unknown") }}</span></span>
        </div>
      </div>
      <div v-if="detail.error" class="server-error">{{ detail.error }}</div>
      <div v-if="xray.error && xray.container_exists" class="server-error">Xray: {{ xray.error }}</div>
      <div class="summary-grid">
        <div><span class="k">AWG container</span><b class="mono">{{ detail.container || "—" }}</b></div>
        <div><span class="k">AWG port</span><b class="mono">{{ detail.listen_port || "—" }}</b></div>
        <div><span class="k">AWG endpoint</span><b class="mono">{{ endpointHost }}:{{ endpointPort }}</b></div>
        <div><span class="k">AWG public key</span><b class="mono key-break">{{ detail.server_public_key || "—" }}</b></div>
        <div><span class="k">AWG subnet</span><b class="mono">{{ detail.subnet_address || "—" }}{{ detail.subnet_cidr ? "/" + detail.subnet_cidr : "" }}</b></div>
        <div><span class="k">Xray container</span><b class="mono">{{ xray.container || server.xray_container || "amnezia-xray" }}</b></div>
        <div><span class="k">Xray port</span><b class="mono">{{ cfOn ? "via Cloudflare Worker" : xray.port || "—" }}</b></div>
        <div><span class="k">Xray endpoint</span><b class="mono key-break">{{ xHost }}:{{ xPort }}</b></div>
        <div><span class="k">Xray connection</span><b class="mono">{{ cfOn ? "WS · TLS · Cloudflare Worker" : `${xray.flow || "—"} · ${xray.security || "—"}` }}</b></div>
        <div><span class="k">Xray public key</span><b class="mono key-break">{{ xray.server_public_key || "—" }}</b></div>
        <div><span class="k">Xray SNI / short ID</span><b class="mono key-break">{{ xray.sni || "—" }} · {{ xray.short_id || "—" }}</b></div>
        <div><span class="k">Client DNS</span><b class="mono">{{ server.client_dns || "—" }}</b></div>
      </div>
      <div v-if="params.length" class="summary-params">{{ params.join(" · ") }}</div>
    </article>

    <div class="protocol-switch" role="tablist" aria-label="VPN protocol">
      <button type="button" class="protocol-btn" :class="{ 'is-active': protocol === 'awg' }" @click="setProtocol('awg')">
        <AppIcon name="shield" :size="15" /> AmneziaWG <span class="pill-count">{{ awgUsers.length }}</span>
      </button>
      <button type="button" class="protocol-btn" :class="{ 'is-active': protocol === 'xray' }" @click="setProtocol('xray')">
        <AppIcon name="activity" :size="15" /> Xray <span class="pill-sub">VLESS+REALITY / Cloudflare WS</span> <span class="pill-count">{{ xrayUsers.length }}</span>
      </button>
    </div>

    <article class="card table-card manage-table-card">
      <header class="card-head">
        <div>
          <h2>{{ isXray ? "Xray users" : "AmneziaWG users" }}</h2>
          <p>
            {{ currentUsers.length }} user{{ currentUsers.length === 1 ? "" : "s" }} ·
            {{ isXray
              ? (xray.container_exists ? (xray.ok ? "server healthy" : (xray.error || xray.status || "not ready")) : "Xray not installed")
              : (detail.container_exists ? (detail.status === "ok" ? "server healthy" : detail.status) : "not installed") }}
            <span v-if="svcLock" class="badge warn">Working: {{ svcLock.message || svcLock.action }}</span>
          </p>
        </div>
        <form class="inline-form" @submit.prevent="createUser">
          <input v-model="newName.value" :placeholder="isXray ? 'New Xray user' : 'New AmneziaWG user'" maxlength="80" required :disabled="!available || loading" />
          <button type="submit" class="primary-btn" :disabled="!available || loading">
            <AppIcon name="plus" :size="15" /> Create {{ isXray ? "Xray" : "AWG" }} user
          </button>
        </form>
      </header>
      <div class="table-wrap">
        <table class="peers-table manage-users-table">
          <thead>
            <tr>
              <th>User</th>
              <th>{{ isXray ? "UUID" : "Client IP" }}</th>
              <th>{{ isXray ? "Flow" : "Public key" }}</th>
              <th>Created</th>
              <th>Config</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="isXray && !xray.container_exists">
              <td colspan="6" class="empty">Xray container "{{ xray.container || "amnezia-xray" }}" not installed on this server. Use Services → Xray core → Install.</td>
            </tr>
            <tr v-else-if="!currentUsers.length">
              <td colspan="6" class="empty">No users yet. Create one above.</td>
            </tr>
            <template v-else>
              <tr v-for="u in currentUsers" :key="u.clientId" :class="{ 'is-locked': rowDisabled(u) }">
                <td>
                  <div class="peer-cell">
                    <div class="peer-avatar">{{ (u.name || "(unnamed)").slice(0, 2).toUpperCase() }}</div>
                    <div>
                      <div class="peer-name">{{ u.name || "(unnamed)" }}</div>
                      <div class="peer-ip">{{ u.creationDate || "" }}</div>
                    </div>
                  </div>
                </td>
                <td class="mono" :title="u.clientId">{{ isXray ? shortKey(u.clientId) : (u.allowed_ip || "—") }}</td>
                <td class="mono" :title="isXray ? '' : u.clientId">{{ isXray ? (u.flow || "—") : shortKey(u.clientId) }}</td>
                <td class="muted">{{ u.creationDate || "—" }}</td>
                <td>
                  <span class="badge" :class="isXray || u.has_config ? 'online' : 'offline'">{{ isXray || u.has_config ? "Ready" : "No key" }}</span>
                </td>
                <td>
                  <div class="row-actions">
                    <button v-if="isXray || u.has_config" class="ghost-btn small" :disabled="rowDisabled(u)" @click="configUser(u)"><AppIcon name="key" :size="14" /> Config / QR</button>
                    <button v-else class="ghost-btn small" :disabled="rowDisabled(u)" @click="resetUser(u)"><AppIcon name="key" :size="14" /> Create config</button>
                    <button v-if="isXray" class="ghost-btn small" :disabled="rowDisabled(u)" @click="resetUser(u)"><AppIcon name="rotate" :size="14" /> Reset UUID</button>
                    <button class="ghost-btn small" :disabled="rowDisabled(u)" @click="renameUser(u)"><AppIcon name="edit" :size="14" /> Rename</button>
                    <button class="ghost-btn small danger" :disabled="rowDisabled(u)" @click="deleteUser(u)"><AppIcon name="trash" :size="14" /> Delete</button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </article>
  </div>
</template>
