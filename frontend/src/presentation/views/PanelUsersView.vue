<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { usePanelUsersStore } from "../../application/stores/panelUsers";
import { useServersStore } from "../../application/stores/servers";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import { PANEL_SERVICES, SERVICE_LABELS } from "../../domain/constants";
import { formatGB, fullDate } from "../../domain/format";
import type { PanelAssignment, PanelUser } from "../../domain/types";
import AppIcon from "../components/AppIcon.vue";
import BaseModal from "../components/BaseModal.vue";

const users = usePanelUsersStore();
const servers = useServersStore();
const jobs = useJobsStore();
const ui = useUiStore();

const modalOpen = ref(false);
const editingId = ref<number | null>(null);
const configPickerUser = ref<PanelUser | null>(null);
const configBusy = ref<string>("");

const form = reactive({
  name: "",
  note: "",
  expiresLocal: "",
  dataLimitGb: 0,
  speedLimitMbps: 0,
  enabled: true,
  assignments: new Set<string>(),
});

function openModal(user?: PanelUser) {
  editingId.value = user?.id || null;
  form.name = user?.name || "";
  form.note = user?.note || "";
  const d = user?.expires_at ? new Date(user.expires_at * 1000) : null;
  form.expiresLocal = d ? toLocalInput(d) : "";
  form.dataLimitGb = user?.data_limit_gb || 0;
  form.speedLimitMbps = user?.speed_limit_mbps || 0;
  form.enabled = user?.enabled ?? true;
  form.assignments = new Set((user?.assignments || []).map((a) => `${a.server_id}:${a.service}`));
  modalOpen.value = true;
}

function toLocalInput(d: Date) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function toggleAssignment(serverId: number, service: string) {
  const key = `${serverId}:${service}`;
  if (form.assignments.has(key)) form.assignments.delete(key);
  else form.assignments.add(key);
}
function collectAssignments() {
  const map = new Map<number, string[]>();
  for (const key of form.assignments) {
    const [sid, svc] = key.split(":");
    const id = Number(sid);
    if (!map.has(id)) map.set(id, []);
    map.get(id)!.push(svc);
  }
  return Array.from(map.entries()).map(([server_id, services]) => ({ server_id, services }));
}
async function submit() {
  if (!form.name.trim()) {
    users.formError = "User name is required";
    return;
  }
  const payload: Record<string, any> = {
    name: form.name.trim(),
    note: form.note.trim(),
    enabled: form.enabled,
    expires_at: form.expiresLocal ? Math.floor(new Date(form.expiresLocal).getTime() / 1000) : null,
    data_limit_gb: Number(form.dataLimitGb) || 0,
    speed_limit_mbps: Number(form.speedLimitMbps) || 0,
    assignments: collectAssignments(),
  };
  const ok = await users.saveUser(editingId.value, payload);
  if (ok) modalOpen.value = false;
}

function assignmentSummary(u: PanelUser) {
  return u.assignments || [];
}
function statusClass(status?: string) {
  return status === "active" ? "online" : status === "working" ? "warn" : status === "data_limit" || status === "pending" ? "warn" : "offline";
}
function userStatus(u: PanelUser) {
  return jobs.activeJobFor("user", u.id) ? "working" : u.status;
}
function userStatusText(u: PanelUser) {
  const job = jobs.activeJobFor("user", u.id);
  return job ? job.message || "Working" : u.status;
}
async function generateConfig(user: PanelUser, assignment: PanelAssignment) {
  configBusy.value = `${assignment.server_id}:${assignment.service}`;
  try {
    const result = await users.generateConfig(user, assignment);
    if (result.type === "links") {
      const links = result.links || {};
      ui.toast(links.tg_link ? `Link ready: ${links.tg_link}` : "No link configured for this service");
    } else if (result.type === "config") {
      configPickerUser.value = null;
      ui.toast("Config and files ready");
    }
  } catch (err: any) {
    ui.toast("Config failed: " + (err?.message || err), "err");
  } finally {
    configBusy.value = "";
  }
}
const availableServices = PANEL_SERVICES;

onMounted(async () => {
  await Promise.all([users.load(), servers.load()]);
});
</script>

<template>
  <div class="view panel-users-view">
    <div class="view-head view-toolbar">
      <div class="view-actions">
        <button class="ghost-btn" @click="users.load()"><AppIcon name="refresh" :size="15" /> Refresh</button>
        <button class="primary-btn" @click="openModal()"><AppIcon name="plus" :size="15" /> Add user</button>
      </div>
    </div>

    <div v-if="users.error" class="banner"><AppIcon name="alert" :size="16" /> Failed to load users: {{ users.error }}</div>
    <article class="card table-card">
      <div v-if="!users.users.length" class="empty">No panel users yet. Click <b>Add user</b> to create one with service assignments and limits.</div>
      <div v-else class="table-wrap">
        <table class="peers-table panel-users-table">
          <thead>
            <tr><th>User</th><th>Status</th><th>Expires</th><th>Data usage</th><th>Speed</th><th>Services / protocols</th><th>Actions</th></tr>
          </thead>
          <tbody>
            <tr v-for="u in users.users" :key="u.id" :class="{ 'is-locked': jobs.activeJobFor('user', u.id) || !!u.active_job }">
              <td>
                <div class="peer-cell">
                  <div class="peer-avatar">{{ (u.name || "?").slice(0, 2).toUpperCase() }}</div>
                  <div>
                    <div class="peer-name">{{ u.name }} <span v-if="jobs.activeJobFor('user', u.id) || u.active_job" class="lock-pill"><AppIcon name="lock" :size="11" /> working</span></div>
                    <div class="peer-ip">{{ u.note || "" }}</div>
                  </div>
                </div>
              </td>
              <td>
                <span class="badge" :class="statusClass(userStatus(u))" :title="u.blocked_reason || ''">
                  {{ userStatusText(u) }}
                </span>
              </td>
              <td class="muted">{{ u.expires_at ? fullDate(u.expires_at) : "Never" }}</td>
              <td>
                <template v-if="u.data_limit_bytes">
                  <div class="pu-usage">
                    <span>{{ formatGB(u.used_gb) }} / {{ formatGB(u.data_limit_gb) }} GB</span>
                    <div class="job-progress small"><div class="job-progress-fill" :style="{ width: Math.min(100, (u.used_bytes / u.data_limit_bytes) * 100) + '%' }"></div></div>
                  </div>
                </template>
                <span v-else class="muted">{{ formatGB(u.used_gb) }} GB / ∞</span>
              </td>
              <td class="mono">{{ u.speed_limit_mbps ? `${u.speed_limit_mbps} Mbps` : "Unlimited" }}</td>
              <td>
                <div v-if="u.assignments?.length" class="pu-tags">
                  <span v-for="a in assignmentSummary(u)" :key="a.server_id + ':' + a.service" class="pu-tag" :class="{ on: a.active }" :title="`${a.server_name} · ${a.label}`">
                    {{ a.server_name }} · {{ SERVICE_LABELS[a.service] || a.service }}<template v-if="!a.active"> ({{ a.status || "off" }})</template>
                  </span>
                </div>
                <span v-else class="muted">No services</span>
              </td>
              <td>
                <div class="row-actions">
                  <button class="ghost-btn small" :disabled="!!jobs.activeJobFor('user', u.id)" @click="configPickerUser = u"><AppIcon name="key" :size="14" /> Configs</button>
                  <button class="ghost-btn small" :disabled="!!jobs.activeJobFor('user', u.id)" @click="openModal(u)"><AppIcon name="edit" :size="14" /> Edit</button>
                  <button class="ghost-btn small danger" :disabled="!!jobs.activeJobFor('user', u.id)" @click="users.removeUser(u)"><AppIcon name="trash" :size="14" /> Delete</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>

    <BaseModal :open="modalOpen" :title="editingId ? `Edit user — ${form.name}` : 'Add user'" wide @close="modalOpen = false">
      <form class="form-grid" @submit.prevent="submit">
        <label>User name<input v-model="form.name" required maxlength="80" placeholder="alice" /></label>
        <label>Note<input v-model="form.note" maxlength="500" placeholder="Optional note" /></label>
        <label>Expiration time<input v-model="form.expiresLocal" type="datetime-local" /></label>
        <label>Data limit (GB, 0 = unlimited)<input v-model.number="form.dataLimitGb" type="number" min="0" step="0.1" /></label>
        <label>Speed limit (Mbps, 0 = unlimited)<input v-model.number="form.speedLimitMbps" type="number" min="0" step="0.1" /></label>
        <label class="check-label"><input v-model="form.enabled" type="checkbox" /> Enabled</label>
        <div class="pu-assignments-box form-span">
          <div class="provision-title">Service access &amp; protocols</div>
          <div v-if="!servers.servers.length" class="hint">No servers yet. Add a server first.</div>
          <div v-else class="pu-assignments">
            <div v-for="s in servers.servers" :key="s.id" class="pu-assign-server">
              <div class="pu-assign-title">{{ s.name }} <span class="mono">{{ s.ssh_host }}</span></div>
              <div class="assign-checks">
                <label v-for="svc in availableServices" :key="svc" class="check-label">
                  <input type="checkbox" :checked="form.assignments.has(`${s.id}:${svc}`)" @change="toggleAssignment(s.id, svc)" />
                  {{ SERVICE_LABELS[svc] }}
                </label>
              </div>
            </div>
          </div>
        </div>
        <div v-if="users.formError" class="form-error form-span"><AppIcon name="alert" :size="15" /> {{ users.formError }}</div>
        <div class="modal-actions form-span">
          <button type="button" class="ghost-btn" @click="modalOpen = false">Cancel</button>
          <button type="submit" class="primary-btn" :disabled="users.saving">
            <AppIcon :name="users.saving ? 'refresh' : 'save'" :size="15" :class="{ spin: users.saving }" />
            {{ users.saving ? "Saving…" : "Save & sync user" }}
          </button>
        </div>
      </form>
    </BaseModal>

    <BaseModal :open="!!configPickerUser" :title="`Configs — ${configPickerUser?.name || ''}`" @close="configPickerUser = null">
      <div v-if="configPickerUser" class="pu-config-list">
        <div v-if="!configPickerUser.assignments?.length" class="empty">This user has no service assignments. Edit the user and select services first.</div>
        <div v-for="a in configPickerUser.assignments" :key="a.server_id + ':' + a.service" class="pu-config-row">
          <div>
            <b>{{ a.server_name }}</b> · {{ SERVICE_LABELS[a.service] || a.service }}
            <span class="badge" :class="a.active ? 'online' : 'offline'">{{ a.active ? "Ready" : a.status || "inactive" }}</span>
          </div>
          <button
            class="primary-btn small"
            :disabled="!a.active || !!configBusy"
            @click="generateConfig(configPickerUser, a)"
          >
            <AppIcon :name="configBusy === `${a.server_id}:${a.service}` ? 'refresh' : 'key'" :size="14" :class="{ spin: configBusy === `${a.server_id}:${a.service}` }" />
            Generate config
          </button>
        </div>
      </div>
    </BaseModal>
  </div>
</template>
