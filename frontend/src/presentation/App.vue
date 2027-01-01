<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useJobsStore } from "../application/stores/jobs";
import { useServersStore } from "../application/stores/servers";
import { useUiStore } from "../application/stores/ui";
import { useWorkspaceStore } from "../application/stores/workspace";
import AppIcon from "./components/AppIcon.vue";
import ConfigModal from "./components/ConfigModal.vue";
import JobsTray from "./components/JobsTray.vue";
import ServerModal from "./components/ServerModal.vue";
import ToastHost from "./components/ToastHost.vue";

const route = useRoute();
const router = useRouter();
const ui = useUiStore();
const jobs = useJobsStore();
const servers = useServersStore();
const workspace = useWorkspaceStore();

const pageTitle = computed(() => {
  if (route.meta.workspace) return "Server workspace";
  return String(route.meta.title || "Amnezia Tower");
});
const pageDesc = computed(() => {
  if (route.meta.workspace) {
    if (workspace.server) {
      return `${workspace.server.name} · ${workspace.server.ssh_user}@${workspace.server.ssh_host}:${workspace.server.ssh_port}`;
    }
    return "Server details, services, users and provisioning";
  }
  return String(route.meta.desc || "Self-hosted VPN control plane");
});

function isActive(path: string) {
  return route.path === path || route.path.startsWith(path + "/");
}
function sidebarServerOnline(s: any) {
  return s.last_seen ? !!s.tracker_reachable : s.last_status === "ok";
}
async function goServer(id: number) {
  ui.toggleSidebar(false);
  await router.push(`/servers/${id}/dashboard`);
}
function openAddServer() {
  ui.toggleSidebar(false);
  servers.openServerModal();
}

watch(
  () => route.fullPath,
  () => {
    ui.toggleSidebar(false);
    document.title = `${pageTitle.value} · Amnezia Tower`;
  },
);
watch(pageTitle, (title) => {
  document.title = `${title} · Amnezia Tower`;
});

onMounted(() => {
  servers.load();
  jobs.startPolling();
});
onBeforeUnmount(() => jobs.stopPolling());
</script>

<template>
  <div class="app-shell">
    <div class="backdrop"></div>
    <aside class="sidebar" :class="{ open: ui.sidebarOpen }">
      <div class="sidebar-brand">
        <div class="logo"><AppIcon name="shield" :size="21" :stroke="2" /></div>
        <div>
          <strong>Amnezia Tower</strong>
          <span>Self-hosted VPN control plane</span>
        </div>
      </div>
      <nav class="sidebar-nav">
        <RouterLink to="/activity" class="side-link" :class="{ 'is-active': isActive('/activity') }" @click="ui.toggleSidebar(false)">
          <span class="side-ico"><AppIcon name="activity" :size="16" /></span> Overview
        </RouterLink>
        <RouterLink to="/servers" class="side-link" :class="{ 'is-active': isActive('/servers') }" @click="ui.toggleSidebar(false)">
          <span class="side-ico"><AppIcon name="server" :size="16" /></span> All servers
        </RouterLink>
        <RouterLink to="/configs" class="side-link" :class="{ 'is-active': isActive('/configs') }" @click="ui.toggleSidebar(false)">
          <span class="side-ico"><AppIcon name="settings" :size="16" /></span> Configs
        </RouterLink>
        <RouterLink to="/users" class="side-link" :class="{ 'is-active': isActive('/users') }" @click="ui.toggleSidebar(false)">
          <span class="side-ico"><AppIcon name="users" :size="16" /></span> Access &amp; quotas
        </RouterLink>
      </nav>
      <div class="sidebar-section-head">
        <span>Servers</span>
        <button class="sidebar-add" title="Add server" aria-label="Add server" @click="openAddServer"><AppIcon name="plus" :size="14" /></button>
      </div>
      <div class="sidebar-servers">
        <div v-if="servers.loading && !servers.servers.length" class="sidebar-empty">Loading servers…</div>
        <div v-else-if="!servers.servers.length" class="sidebar-empty">No servers yet. Click + to add one.</div>
        <button
          v-for="s in servers.servers"
          :key="s.id"
          type="button"
          class="side-server"
          :class="{ 'is-active': route.params.id && Number(route.params.id) === s.id }"
          @click="goServer(s.id)"
        >
          <span class="side-dot" :class="sidebarServerOnline(s) ? 'on' : 'off'"></span>
          <span class="side-server-text"><b>{{ s.name }}</b><small class="mono">{{ s.ssh_host }}</small></span>
        </button>
      </div>
      <div class="sidebar-footer">Local Docker · SSH management</div>
    </aside>

    <main class="main-shell">
      <header class="topbar">
        <div class="brand">
          <button class="icon-btn sidebar-toggle" aria-label="Toggle menu" @click="ui.toggleSidebar()"><AppIcon name="menu" :size="18" /></button>
          <div class="brand-text">
            <h1>{{ pageTitle }}</h1>
            <p>{{ pageDesc }}</p>
          </div>
        </div>
        <div class="controls">
          <button class="ghost-btn small jobs-button" title="Background jobs" @click="ui.jobsModalOpen = true">
            <AppIcon name="layers" :size="15" /> Jobs <span class="pill-count">{{ jobs.activeCount }}</span>
          </button>
          <button class="icon-btn theme-toggle" :title="ui.theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'" :aria-label="ui.theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'" @click="ui.toggleTheme()">
            <AppIcon :name="ui.theme === 'dark' ? 'sun' : 'moon'" :size="17" />
          </button>
        </div>
      </header>
      <div class="content-shell">
        <RouterView />
      </div>
    </main>

    <ServerModal />
    <ConfigModal />
    <JobsTray />
    <ToastHost />
  </div>
</template>
