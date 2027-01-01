<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useServersStore } from "../../application/stores/servers";
import { useDatabaseStore } from "../../application/stores/database";
import { useJobsStore } from "../../application/stores/jobs";
import { shortKey } from "../../domain/format";
import AppIcon from "../components/AppIcon.vue";

const servers = useServersStore();
const database = useDatabaseStore();
const jobs = useJobsStore();
const router = useRouter();
const dbInput = ref<HTMLInputElement | null>(null);

const dbLocked = computed(() => !!jobs.activeJobFor("database", "tower"));

function statusBadgeClass(status?: string) {
  return status === "ok" ? "online" : status === "no_container" ? "warn" : status === "error" ? "offline" : "offline";
}
function statusLabel(status?: string) {
  return status === "ok" ? "AWG ready" : status === "no_container" ? "AWG missing" : status === "error" ? "AWG error" : "Not checked";
}
function endpoint(s: any) {
  const port = s.detected_port || s.client_endpoint_port || "—";
  return s.client_endpoint_host ? `${s.client_endpoint_host}:${s.client_endpoint_port || port}` : `${s.ssh_host}:${port}`;
}
async function openServer(id: number, tab = "dashboard") {
  await router.push(`/servers/${id}/${tab}`);
}
function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  database.importDatabase(file).finally(() => {
    input.value = "";
  });
}

onMounted(async () => {
  await Promise.all([servers.load(), database.load()]);
});
</script>

<template>
  <div class="view servers-view">
    <div class="view-head view-toolbar">
      <div class="view-actions">
        <button class="ghost-btn" @click="servers.load()"><AppIcon name="refresh" :size="15" /> Refresh</button>
        <button class="primary-btn" @click="servers.openServerModal()"><AppIcon name="plus" :size="15" /> Add server</button>
      </div>
    </div>

    <article class="card database-card">
      <header class="card-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="database" :size="19" /></span>
          <div>
            <h3>Tower database</h3>
            <p>Backup, move or restore the Amnezia Tower database</p>
          </div>
        </div>
        <span class="badge" :class="database.info?.app_id === 'amnezia-tower' ? 'online' : 'warn'">
          {{ database.info?.app_id || "amnezia-tower" }} · {{ database.info?.backend || "sqlite" }} · schema v{{ database.info?.schema_version ?? "?" }}
        </span>
      </header>
      <div class="database-grid">
        <div class="db-stat">
          <span class="k">Database ({{ database.info?.backend || "sqlite" }})</span>
          <b class="mono">{{ database.info?.filename || "activity.db" }}</b>
        </div>
        <div class="db-stat">
          <span class="k">Schema version</span>
          <b>v{{ database.info?.schema_version ?? "?" }} / panel v{{ database.info?.current_schema_version ?? "?" }}</b>
        </div>
        <div class="db-stat">
          <span class="k">Compatibility</span>
          <b>{{ database.info?.compatible ? "Current" : "Needs newer panel" }}</b>
        </div>
        <div class="db-actions">
          <button class="primary-btn small" :disabled="dbLocked" @click="database.exportDatabase()">
            <AppIcon name="download" :size="14" /> Export DB
          </button>
          <button class="ghost-btn small" :disabled="dbLocked" @click="dbInput?.click()">
            <AppIcon name="upload" :size="14" /> Import DB
          </button>
          <input ref="dbInput" type="file" accept=".db,.sqlite,.sqlite3,application/octet-stream" class="hidden" @change="onImportFile" />
        </div>
      </div>
      <p class="hint">Export downloads a consistent portable SQLite snapshot (from SQLite or PostgreSQL). Import accepts only Amnezia Tower databases whose schema version is not lower than v{{ database.info?.current_schema_version ?? "?" }} and applies them to the active backend.</p>
    </article>

    <div v-if="servers.error" class="banner"><AppIcon name="alert" :size="16" /> Failed to load servers: {{ servers.error }}</div>
    <div v-if="servers.loading && !servers.servers.length" class="card empty-card">Loading servers…</div>
    <div v-else-if="!servers.servers.length" class="card empty-card">
      No servers yet. Click <b>Add server</b> to connect one over SSH.
    </div>
    <div v-else class="servers-grid">
      <article v-for="s in servers.servers" :key="s.id" class="card server-card" :class="{ 'is-locked': jobs.isLocked('server', s.id) }">
        <div v-if="jobs.activeJobFor('server', s.id)" class="job-progress-wrap">
          <span class="badge warn"><AppIcon name="lock" :size="12" /> Locked · {{ jobs.activeJobFor("server", s.id)?.message || jobs.activeJobFor("server", s.id)?.action }}</span>
          <div class="job-progress small"><div class="job-progress-fill" :style="{ width: `${jobs.activeJobFor('server', s.id)?.progress || 0}%` }"></div></div>
        </div>
        <header class="server-head">
          <div>
            <h3>{{ s.name }}</h3>
            <div class="server-host mono">{{ s.ssh_user }}@{{ s.ssh_host }}:{{ s.ssh_port }}</div>
          </div>
          <div class="server-head-badges">
            <span v-if="s.last_seen" class="badge" :class="s.tracker_reachable ? 'online' : 'offline'" :title="s.tracker_error || 'Tracker status'">
              {{ s.tracker_reachable ? "Online" : "Offline" }}
            </span>
            <span class="badge" :class="statusBadgeClass(s.last_status)" :title="s.last_error || ''">{{ statusLabel(s.last_status) }}</span>
          </div>
        </header>
        <div class="server-grid">
          <div><span class="k">AWG container</span><b class="mono">{{ s.container }}</b></div>
          <div><span class="k">AWG port</span><b class="mono">{{ s.detected_port || s.client_endpoint_port || "—" }}</b></div>
          <div><span class="k">AWG endpoint</span><b class="mono">{{ endpoint(s) }}</b></div>
          <div><span class="k">Server public key</span><b class="mono">{{ shortKey(s.server_public_key) }}</b></div>
        </div>
        <div v-if="s.last_error" class="server-error">{{ s.last_error }}</div>
        <footer class="server-actions">
          <button class="primary-btn small" :disabled="jobs.isLocked('server', s.id)" @click="openServer(s.id, 'dashboard')"><AppIcon name="external" :size="14" /> Open</button>
          <button class="ghost-btn small" :disabled="jobs.isLocked('server', s.id)" @click="openServer(s.id, 'users')"><AppIcon name="users" :size="14" /> Users & configs</button>
          <button class="ghost-btn small" :disabled="jobs.isLocked('server', s.id)" @click="servers.probeServer(s.id)"><AppIcon name="refresh" :size="14" /> Refresh</button>
          <button class="ghost-btn small" :disabled="jobs.isLocked('server', s.id)" @click="servers.openServerModal(s)"><AppIcon name="edit" :size="14" /> Edit</button>
          <button class="ghost-btn small danger" :disabled="jobs.isLocked('server', s.id)" @click="servers.removeServer(s.id)"><AppIcon name="trash" :size="14" /> Delete</button>
        </footer>
      </article>
    </div>
  </div>
</template>
