<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useWorkspaceStore } from "../../application/stores/workspace";
import { useJobsStore } from "../../application/stores/jobs";
import AppIcon from "../components/AppIcon.vue";
import ServerDashboard from "../components/ServerDashboard.vue";
import ServerSettings from "../components/ServerSettings.vue";
import ServerServices from "../components/ServerServices.vue";
import ServerUsers from "../components/ServerUsers.vue";

const route = useRoute();
const router = useRouter();
const ws = useWorkspaceStore();
const jobs = useJobsStore();

const tabs = [
  { id: "dashboard", label: "Dashboard", icon: "activity" },
  { id: "services", label: "Services", icon: "layers" },
  { id: "users", label: "Users & Configs", icon: "users" },
  { id: "settings", label: "Settings", icon: "settings" },
];

const serverId = computed(() => Number(route.params.id));
const activeTab = computed(() => String(route.params.tab || "dashboard"));
const detail = computed(() => ws.detail);
const server = computed(() => ws.server);
const xray = computed(() => ws.detail?.xray || {});
const loading = computed(() => ws.loading);

function statusClass(ok: boolean) {
  return ok ? "online" : "offline";
}

async function loadForRoute() {
  if (!Number.isFinite(serverId.value) || !serverId.value) return;
  try {
    await ws.load(serverId.value, activeTab.value);
  } catch {
    /* ws.error set */
  }
}
function setTab(tab: string) {
  router.push(`/servers/${serverId.value}/${tab}`);
}
function statusLabel(s: string | undefined, ok: boolean) {
  return ok ? "Healthy" : s === "no_container" ? "Missing" : s === "error" ? "Error" : "Not checked";
}

watch(
  () => [route.params.id, route.params.tab],
  () => {
    if (Number(route.params.id) !== ws.serverId || String(route.params.tab || "dashboard") !== ws.activeTab) {
      loadForRoute();
    }
  },
  { immediate: true },
);
onBeforeUnmount(() => ws.resetLogs());
</script>

<template>
  <div class="view workspace-view">
    <div class="ws-head card">
      <div class="ws-title-wrap">
        <button class="ghost-btn small" @click="router.push('/servers')"><AppIcon name="back" :size="15" /> Servers</button>
        <div>
          <h2>{{ server?.name || (loading ? "Loading server…" : "Server") }}</h2>
          <p class="mono">
            <template v-if="server">{{ server.ssh_user }}@{{ server.ssh_host }}:{{ server.ssh_port }} · {{ detail?.docker_version ? `Docker ${detail.docker_version}` : detail?.docker_installed ? "Docker installed" : "Docker missing" }}</template>
            <template v-else>—</template>
          </p>
        </div>
      </div>
      <div class="ws-head-actions">
        <span v-if="detail" class="proto-badges">
          <span class="proto-badge"><span class="proto-label">AWG</span><span class="badge" :class="statusClass(detail.status === 'ok')">{{ statusLabel(detail.status, detail.status === "ok") }}</span></span>
          <span class="proto-badge"><span class="proto-label">Xray</span><span class="badge" :class="statusClass(!!xray.ok)" :title="xray.error || ''">{{ statusLabel(xray.status, !!xray.ok) }}</span></span>
        </span>
        <button class="ghost-btn" :disabled="loading" @click="ws.refresh()">
          <AppIcon name="refresh" :size="16" :class="{ spin: loading }" /> Refresh
        </button>
        <button class="primary-btn" @click="setTab('settings')"><AppIcon name="zap" :size="16" /> Provision / repair</button>
      </div>
    </div>

    <nav class="ws-tabs" aria-label="Server sections">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        class="ws-tab"
        :class="{ 'is-active': activeTab === tab.id }"
        @click="setTab(tab.id)"
      >
        <AppIcon :name="tab.icon" :size="15" /> {{ tab.label }}
      </button>
    </nav>

    <div v-if="ws.error" class="card empty-card server-error">
      <AppIcon name="alert" :size="18" /> Failed to load server: {{ ws.error }}
    </div>
    <div v-else-if="loading && !detail" class="card empty-card">
      <AppIcon name="refresh" :size="18" class="spin" /> Loading server over SSH…
    </div>
    <template v-else-if="detail && ws.services">
      <div v-show="activeTab === 'dashboard'" class="ws-panel">
        <ServerDashboard />
      </div>
      <div v-show="activeTab === 'services'" class="ws-panel">
        <ServerServices />
      </div>
      <div v-show="activeTab === 'users'" class="ws-panel">
        <ServerUsers />
      </div>
      <div v-show="activeTab === 'settings'" class="ws-panel">
        <ServerSettings />
      </div>
    </template>
    <div v-else class="card empty-card">Select server sections to continue.</div>
  </div>
</template>
