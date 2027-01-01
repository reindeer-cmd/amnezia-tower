<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import { useWorkspaceStore } from "../../application/stores/workspace";
import { useJobsStore } from "../../application/stores/jobs";
import { SERVICE_ICONS } from "../../domain/constants";
import { formatBytes, formatNumber, fmtUptime, percent, relTime } from "../../domain/format";
import AppIcon from "./AppIcon.vue";
import Sparkline from "./Sparkline.vue";

const ws = useWorkspaceStore();
const jobs = useJobsStore();
const router = useRouter();

const detail = computed<any>(() => ws.detail || {});
const server = computed<any>(() => detail.value.server || {});
const servicesData = computed<any>(() => ws.services || { services: {}, order: [] });
const services = computed<any>(() => servicesData.value.services || {});
const xray = computed<any>(() => detail.value.xray || {});
const cf = computed(() => services.value.cloudflare?.config || {});
const awgUsers = computed(() => (detail.value.users || []).length);
const xrayUsers = computed(() => (xray.value.users || []).length);
const runningServices = computed(() =>
  (servicesData.value.order || []).filter((id: string) => services.value[id]?.running).length,
);
const history = computed<any>(() => ws.history);
const latest = computed(() => history.value?.latest || null);
const series = computed<any[]>(() => history.value?.series || []);
const loadValues = computed(() => series.value.map((p: any) => p.load1));
const memValues = computed(() => series.value.map((p: any) => (p.mem_total ? (p.mem_used / p.mem_total) * 100 : null)));
const diskValues = computed(() => series.value.map((p: any) => (p.disk_total ? (p.disk_used / p.disk_total) * 100 : null)));

function healthClass(svc: any) {
  const h = svc?.health || "missing";
  return h === "running" || h === "healthy" ? "online" : h === "missing" ? "offline" : "warn";
}
function healthLabel(svc: any) {
  const h = svc?.health || "missing";
  return { running: "Running", healthy: "Healthy", stopped: "Stopped", missing: "Not installed", unhealthy: "Unhealthy" }[h as string] || h;
}
function openService(id: string) {
  ws.selectedService = id;
  router.push(`/servers/${ws.serverId}/services`);
}
function setHistoryRange(range: string) {
  ws.refreshHistory(range);
}
</script>

<template>
  <div class="dashboard-stack">
    <div class="kpis dashboard-kpis">
      <article class="card kpi">
        <div class="kpi-top"><span class="kpi-label">AWG users</span><AppIcon name="shield" :size="17" /></div>
        <div class="kpi-value">{{ awgUsers }}</div>
        <div class="kpi-sub">{{ detail.listen_port ? `UDP ${detail.listen_port}` : "not installed" }}</div>
      </article>
      <article class="card kpi">
        <div class="kpi-top"><span class="kpi-label">Xray users</span><AppIcon name="activity" :size="17" /></div>
        <div class="kpi-value">{{ xrayUsers }}</div>
        <div class="kpi-sub">{{ xray.ok ? (cf.enabled && cf.config_ready ? "Cloudflare Worker" : `VLESS + ${String(xray.security || "reality").toUpperCase()}`) : "not installed" }}</div>
      </article>
      <article class="card kpi">
        <div class="kpi-top"><span class="kpi-label">Services running</span><AppIcon name="layers" :size="17" /></div>
        <div class="kpi-value">{{ runningServices }} / {{ (servicesData.order || []).length }}</div>
        <div class="kpi-sub">AWG · Xray · DNS · Proxy · CF</div>
      </article>
      <article class="card kpi">
        <div class="kpi-top"><span class="kpi-label">SSH host</span><AppIcon name="server" :size="17" /></div>
        <div class="kpi-value small-value mono">{{ server.ssh_host || "—" }}</div>
        <div class="kpi-sub mono">{{ server.ssh_user || "root" }}@{{ server.ssh_port || 22 }}</div>
      </article>
    </div>

    <div class="dash-grid">
      <article class="card dash-card">
        <header class="card-head">
          <div class="head-with-icon">
            <span class="icon-tile"><AppIcon name="layers" :size="18" /></span>
            <div><h3>Services</h3><p>Click a service to manage it</p></div>
          </div>
          <button class="ghost-btn small" @click="router.push(`/servers/${ws.serverId}/services`)">Open services <AppIcon name="chevron" :size="14" /></button>
        </header>
        <div class="dash-services">
          <button
            v-for="id in servicesData.order"
            :key="id"
            type="button"
            class="dash-service"
            @click="openService(id)"
          >
            <span class="service-icon small"><AppIcon :name="SERVICE_ICONS[id] || 'layers'" :size="16" /></span>
            <span class="dash-service-text"><b>{{ services[id]?.label || id }}</b><small>{{ services[id]?.container || "" }}</small></span>
            <span class="badge" :class="healthClass(services[id])">{{ healthLabel(services[id]) }}</span>
          </button>
        </div>
      </article>

      <article class="card dash-card">
        <header class="card-head">
          <div class="head-with-icon">
            <span class="icon-tile"><AppIcon name="users" :size="18" /></span>
            <div><h3>Users &amp; configs</h3><p>Quick access to VPN users</p></div>
          </div>
          <button class="ghost-btn small" @click="router.push(`/servers/${ws.serverId}/users`)">Manage users <AppIcon name="chevron" :size="14" /></button>
        </header>
        <div class="dash-user-summary">
          <div><span><AppIcon name="shield" :size="14" /> AmneziaWG</span><b>{{ awgUsers }} users</b></div>
          <div><span><AppIcon name="activity" :size="14" /> Xray</span><b>{{ xrayUsers }} users</b></div>
          <div>
            <span><AppIcon :name="cf.enabled && cf.config_ready ? 'cloud' : 'globe'" :size="14" /> Xray endpoint</span>
            <b class="mono">{{ cf.enabled && cf.config_ready ? (cf.worker_host || "Cloudflare Worker") : `${xray.endpoint_host || server.ssh_host || "—"}:${xray.port || 443}` }}</b>
          </div>
        </div>
      </article>
    </div>

    <article class="card history-card">
      <header class="card-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="activity" :size="18" /></span>
          <div>
            <h3>Server history</h3>
            <p>Collected by the tower panel over SSH · {{ history?.sample_count || 0 }} samples</p>
          </div>
        </div>
        <div class="card-head-actions">
          <span v-if="latest" class="badge" :class="latest.reachable ? 'online' : 'offline'">{{ latest.reachable ? "Reachable" : "Unreachable" }}</span>
          <div class="segmented small-seg">
            <button v-for="r in ['1h', '6h', '24h', '7d']" :key="r" type="button" class="range-btn" :class="{ 'is-active': ws.historyRange === r }" @click="setHistoryRange(r)">{{ r }}</button>
          </div>
          <button class="icon-btn" title="Refresh history" @click="ws.refreshHistory()"><AppIcon name="refresh" :size="15" /></button>
        </div>
      </header>
      <div v-if="!latest" class="history-empty">No history collected yet — the tracker runs shortly after startup.</div>
      <template v-else>
        <div v-if="latest.error" class="server-error"><AppIcon name="alert" :size="14" /> {{ latest.error }}</div>
        <div class="history-metrics">
          <div class="history-metric"><span class="k"><AppIcon name="server" :size="13" /> Host</span><b>{{ latest.hostname || "—" }}</b><small>{{ latest.os_name || "" }}</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="clock" :size="13" /> Uptime</span><b>{{ fmtUptime(latest.uptime_s) }}</b><small>{{ latest.latency_ms != null ? Math.round(latest.latency_ms) + " ms SSH" : "" }}</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="cpu" :size="13" /> Load (1m)</span><b>{{ latest.load1 == null ? "—" : Number(latest.load1).toFixed(2) }}</b><small>{{ latest.cpu_count ? latest.cpu_count + " CPUs" : "" }}</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="layers" :size="13" /> Memory</span><b>{{ formatBytes(latest.mem_used) }} / {{ formatBytes(latest.mem_total) }}</b><small>{{ percent(latest.mem_used, latest.mem_total) }} used</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="disk" :size="13" /> Disk /</span><b>{{ formatBytes(latest.disk_used) }} / {{ formatBytes(latest.disk_total) }}</b><small>{{ percent(latest.disk_used, latest.disk_total) }} used</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="network" :size="13" /> Network total</span><b>RX {{ formatBytes(latest.net_rx) }} · TX {{ formatBytes(latest.net_tx) }}</b><small>cumulative</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="layers" :size="13" /> Containers</span><b>{{ latest.docker_running }} / {{ latest.docker_total }} running</b><small>Docker</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="users" :size="13" /> VPN users seen</span><b>AWG {{ latest.awg_peers }} ({{ latest.awg_online }} online)</b><small>Xray {{ latest.xray_clients }} clients</small></div>
          <div class="history-metric"><span class="k"><AppIcon name="clock" :size="13" /> Last collected</span><b>{{ latest.ts ? new Date(latest.ts * 1000).toLocaleString() : "—" }}</b><small>{{ relTime(latest.ts) }}</small></div>
        </div>
        <div class="history-charts">
          <div class="history-chart"><span><AppIcon name="zap" :size="13" /> Load 1m</span><Sparkline :values="loadValues" /></div>
          <div class="history-chart"><span><AppIcon name="layers" :size="13" /> Memory %</span><Sparkline :values="memValues" /></div>
          <div class="history-chart"><span><AppIcon name="disk" :size="13" /> Disk %</span><Sparkline :values="diskValues" /></div>
        </div>
      </template>
    </article>
  </div>
</template>
