<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useActivityStore } from "../../application/stores/activity";
import { useServersStore } from "../../application/stores/servers";
import { useUiStore } from "../../application/stores/ui";
import { RANGES, REFRESH_OPTIONS, SERVICE_LABELS } from "../../domain/constants";
import { fmtUptime, formatBytes, formatNumber, fullDate, initials, relTime } from "../../domain/format";
import AppIcon from "../components/AppIcon.vue";
import LineChart from "../components/LineChart.vue";
import Sparkline from "../components/Sparkline.vue";

const activity = useActivityStore();
const servers = useServersStore();
const ui = useUiStore();
const router = useRouter();
const overviewTab = ref<"activity" | "servers">("activity");
const SERVICE_ORDER = ["awg", "xray", "cloudflare", "dns", "telegram_mt", "telegram_web"];
const serverCards = computed(() =>
  servers.servers.map((s) => ({
    server: s,
    latest: activity.serverHistories[s.id]?.latest || null,
  })),
);
const fleetSummary = computed(() => {
  let online = 0;
  let awgPeers = 0;
  let awgOnline = 0;
  let xrayClients = 0;
  let vpnDown = 0;
  let vpnUp = 0;
  let servicesOn = 0;
  let servicesTotal = 0;
  for (const card of serverCards.value) {
    const latest: any = card.latest;
    if (!latest) {
      if (card.server.tracker_reachable || card.server.last_status === "ok") online += 1;
      continue;
    }
    if (latest.reachable) online += 1;
    awgPeers += Number(latest.awg_peers || 0);
    awgOnline += Number(latest.awg_online || 0);
    xrayClients += Number(latest.xray_clients || 0);
    vpnDown += Number(latest.awg_tx || 0);
    vpnUp += Number(latest.awg_rx || 0);
    const svcs = Object.values(latest.services || {});
    servicesTotal += svcs.length;
    servicesOn += svcs.filter((svc: any) => svc?.running).length;
  }
  return {
    online,
    total: serverCards.value.length,
    awgPeers,
    awgOnline,
    xrayClients,
    vpnDown,
    vpnUp,
    servicesOn,
    servicesTotal,
  };
});

function cardReachable(card: { server: any; latest: any }): boolean {
  if (card.latest && card.latest.reachable !== undefined) return !!card.latest.reachable;
  return !!(card.server.tracker_reachable || card.server.last_status === "ok");
}
function cardStatusLabel(card: { server: any; latest: any }): string {
  if (card.latest) return card.latest.reachable ? "Reachable" : "Unreachable";
  if (card.server.tracker_reachable || card.server.last_status === "ok") return "Reachable";
  return card.server.last_status === "error" ? "Probe error" : "No data";
}
function pctValue(used: any, total: any): number {
  const u = Number(used);
  const t = Number(total);
  if (!Number.isFinite(u) || !Number.isFinite(t) || t <= 0) return 0;
  return Math.max(0, Math.min(100, (u / t) * 100));
}
function meterClass(value: number | null): string {
  if (value == null) return "";
  if (value >= 90) return "is-hot";
  if (value >= 75) return "is-warn";
  return "";
}
function cpuPercent(latest: any): number | null {
  if (latest?.load1 == null || !latest?.cpu_count) return null;
  return Math.max(0, Math.min(100, (Number(latest.load1) / Number(latest.cpu_count)) * 100));
}
function containerClass(latest: any): string {
  if (!latest?.docker_total) return "offline";
  return latest.docker_running === latest.docker_total ? "online" : "warn";
}
function serviceEntries(latest: any) {
  const map = latest?.services || {};
  return SERVICE_ORDER.filter((id) => map[id]).map((id) => ({
    id,
    label: map[id]?.label || SERVICE_LABELS[id] || id,
    ...map[id],
  }));
}
function serviceClass(svc: any): string {
  if (!svc) return "off";
  if (svc.running) return "on";
  if (svc.exists) return "warn";
  return "off";
}
function openServer(id: number) {
  void router.push(`/servers/${id}/dashboard`);
}
async function refreshOverview() {
  await Promise.all([servers.load(), activity.load(true)]);
}
const chartColors = computed(() =>
  ui.theme === "light"
    ? { online: "#047857", download: "#0369a1", upload: "#6d28d9" }
    : { online: "#34d399", download: "#38bdf8", upload: "#a78bfa" },
);
const hasServers = computed(() => servers.servers.length > 0);
const checkingServers = computed(() => servers.loading && !servers.servers.length && !servers.error);
const data = computed(() => activity.data);
const server = computed(() => data.value?.server);
const summary = computed(() => data.value?.summary);
const series = computed(() => data.value?.series);
const statusOk = computed(() => server.value?.status === 1);
const footer = computed(() => {
  const s = server.value;
  if (!s) return "Amnezia Tower · waiting for data";
  const since = s.collected_since ? new Date(s.collected_since * 1000).toLocaleString() : "—";
  return `Amnezia Tower · collecting since ${since} · ${s.online_window}s online window`;
});

function onRefreshSelect(event: Event) {
  activity.setRefreshMs(Number((event.target as HTMLSelectElement).value) || 0);
}
function onVisibility() {
  if (!document.hidden && hasServers.value) activity.load(false);
}

watch(
  () => hasServers.value,
  (has) => {
    if (has) {
      if (!activity.timer) activity.start();
    } else if (!servers.loading) {
      activity.reset();
    }
  },
  { immediate: true },
);
watch(
  () => [servers.servers.map((s) => s.id).join(","), activity.range, activity.lastUpdated],
  () => {
    const ids = servers.servers.map((s) => s.id);
    if (ids.length) void activity.loadServerHistories(ids);
  },
  { immediate: true },
);

onMounted(() => {
  document.addEventListener("visibilitychange", onVisibility);
  if (!servers.servers.length && !servers.loading) servers.load();
});
onBeforeUnmount(() => {
  activity.stop();
  document.removeEventListener("visibilitychange", onVisibility);
});
</script>

<template>
  <div class="view activity-view">
    <div v-if="checkingServers" class="card empty-card">
      <AppIcon name="refresh" :size="18" class="spin" /> Checking servers…
    </div>
    <template v-else-if="!hasServers">
      <div v-if="servers.error" class="banner" role="alert">
        <AppIcon name="alert" :size="16" /> Failed to load servers: {{ servers.error }}
      </div>
      <article class="card empty-card add-server-empty">
        <AppIcon name="server" :size="26" />
        <h2>No servers yet</h2>
        <p>Add a server over SSH to start collecting activity and showing the overview.</p>
        <div class="add-server-actions">
          <button class="primary-btn" @click="servers.openServerModal()">
            <AppIcon name="plus" :size="15" /> Add server
          </button>
          <button class="ghost-btn" :disabled="servers.loading" @click="servers.load()">
            <AppIcon name="refresh" :size="15" :class="{ spin: servers.loading }" /> Refresh
          </button>
        </div>
      </article>
    </template>
    <template v-else>
    <div class="view-head view-toolbar">
      <div class="view-context muted">
        <AppIcon name="activity" :size="14" />
        <span>{{ server ? `${server.name} · ${(server.containers || []).join(", ") || "awg"} · ${server.last_scrape ? "scraped " + relTime(server.last_scrape) : "waiting for first scrape"}` : "Live tunnel usage and traffic telemetry" }}</span>
      </div>
      <div class="view-actions wrap-actions">
        <div class="segmented" role="group" aria-label="Time range">
          <button
            v-for="range in RANGES"
            :key="range"
            type="button"
            class="range-btn"
            :class="{ 'is-active': activity.range === range }"
            @click="activity.setRange(range)"
          >
            {{ range }}
          </button>
        </div>
        <select class="ghost-select" aria-label="Auto refresh interval" :value="activity.refreshMs" @change="onRefreshSelect">
          <option v-for="opt in REFRESH_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
        <span class="status-pill" :class="server ? (statusOk ? 'is-ok' : 'is-error') : 'is-loading'">
          <span class="status-dot"></span>
          <span>{{ server ? (statusOk ? "Live" : "Collector error") : "Connecting" }}</span>
        </span>
        <button class="icon-btn" title="Refresh now" aria-label="Refresh now" :disabled="activity.loading || servers.loading" @click="refreshOverview">
          <AppIcon name="refresh" :size="18" :class="{ spin: activity.loading || servers.loading }" />
        </button>
      </div>
    </div>

    <div class="tabs overview-tabs" role="tablist" aria-label="Overview sections">
      <button type="button" class="tab-btn" :class="{ 'is-active': overviewTab === 'activity' }" @click="overviewTab = 'activity'">
        <AppIcon name="activity" :size="15" /> Activity
      </button>
      <button type="button" class="tab-btn" :class="{ 'is-active': overviewTab === 'servers' }" @click="overviewTab = 'servers'">
        <AppIcon name="server" :size="15" /> Server health &amp; usage <span class="pill-count">{{ servers.servers.length }}</span>
      </button>
    </div>

    <div v-if="overviewTab === 'activity' && activity.error" class="banner" role="alert">
      <AppIcon name="alert" :size="16" /> Failed to load dashboard data: {{ activity.error }}
    </div>
    <div v-else-if="overviewTab === 'activity' && server && !statusOk && server.error" class="banner" role="alert">
      <AppIcon name="alert" :size="16" /> Collector error — {{ server.error }}
    </div>

    <template v-if="overviewTab === 'servers'">
    <section class="sov-section" aria-label="Server health and usage">
      <header class="card sov-section-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="server" :size="18" /></span>
          <div>
            <h2>Server health &amp; usage</h2>
            <p>Resource usage, users, traffic and service health across configured servers</p>
          </div>
        </div>
        <div class="sov-summary">
          <span class="sov-summary-pill">
            <i class="sov-summary-dot" :class="fleetSummary.online === fleetSummary.total && fleetSummary.total ? 'on' : 'warn'"></i>
            {{ fleetSummary.online }}/{{ fleetSummary.total }} reachable
          </span>
          <span class="sov-summary-pill">AWG <b>{{ fleetSummary.awgOnline }}/{{ fleetSummary.awgPeers }}</b> online</span>
          <span class="sov-summary-pill">Xray <b>{{ formatNumber(fleetSummary.xrayClients) }}</b> clients</span>
          <span class="sov-summary-pill">Services <b>{{ fleetSummary.servicesOn }}/{{ fleetSummary.servicesTotal }}</b></span>
          <span class="sov-summary-pill">VPN ↓ <b>{{ formatBytes(fleetSummary.vpnDown) }}</b> ↑ <b>{{ formatBytes(fleetSummary.vpnUp) }}</b></span>
        </div>
      </header>
      <div v-if="activity.serverHistoryError" class="hint">{{ activity.serverHistoryError }}</div>
      <div class="sov-grid">
        <article
          v-for="card in serverCards"
          :key="card.server.id"
          class="card sov-card"
          :class="{ 'is-offline': !cardReachable(card) }"
        >
          <header class="sov-card-head">
            <div class="sov-card-title">
              <span class="icon-tile"><AppIcon name="server" :size="17" /></span>
              <div>
                <b>{{ card.server.name }}</b>
                <small class="mono">{{ card.server.ssh_user }}@{{ card.server.ssh_host }}:{{ card.server.ssh_port }}</small>
              </div>
            </div>
            <div class="sov-card-badges">
              <span class="badge" :class="cardReachable(card) ? 'online' : 'offline'">{{ cardStatusLabel(card) }}</span>
              <span v-if="card.latest" class="badge" :class="containerClass(card.latest)">{{ card.latest.docker_running }}/{{ card.latest.docker_total }} containers</span>
            </div>
          </header>

          <template v-if="card.latest">
            <div v-if="card.latest.error" class="server-error"><AppIcon name="alert" :size="14" /> {{ card.latest.error }}</div>
            <div class="sov-meta">
              <span><AppIcon name="server" :size="12" /> {{ card.latest.hostname || "—" }}</span>
              <span>{{ card.latest.os_name || "—" }}</span>
              <span><AppIcon name="clock" :size="12" /> up {{ fmtUptime(card.latest.uptime_s) }}</span>
              <span v-if="card.latest.latency_ms != null">{{ Math.round(card.latest.latency_ms) }} ms SSH</span>
              <span>sampled {{ relTime(card.latest.ts) }}</span>
            </div>

            <div class="sov-resources">
              <div class="sov-resource">
                <div class="sov-resource-head">
                  <span><AppIcon name="cpu" :size="13" /> CPU load</span>
                  <b>{{ card.latest.load1 == null ? "—" : Number(card.latest.load1).toFixed(2) }}</b>
                </div>
                <div class="job-progress small">
                  <div class="job-progress-fill" :class="meterClass(cpuPercent(card.latest))" :style="{ width: `${cpuPercent(card.latest) ?? 0}%` }"></div>
                </div>
                <small>{{ card.latest.cpu_count ? `${card.latest.cpu_count} CPUs · load 1m` : "CPU info unavailable" }}</small>
              </div>
              <div class="sov-resource">
                <div class="sov-resource-head">
                  <span><AppIcon name="layers" :size="13" /> Memory</span>
                  <b>{{ Math.round(pctValue(card.latest.mem_used, card.latest.mem_total)) }}%</b>
                </div>
                <div class="job-progress small">
                  <div class="job-progress-fill" :class="meterClass(pctValue(card.latest.mem_used, card.latest.mem_total))" :style="{ width: `${pctValue(card.latest.mem_used, card.latest.mem_total)}%` }"></div>
                </div>
                <small>{{ formatBytes(card.latest.mem_used) }} / {{ formatBytes(card.latest.mem_total) }}</small>
              </div>
              <div class="sov-resource">
                <div class="sov-resource-head">
                  <span><AppIcon name="disk" :size="13" /> Disk /</span>
                  <b>{{ Math.round(pctValue(card.latest.disk_used, card.latest.disk_total)) }}%</b>
                </div>
                <div class="job-progress small">
                  <div class="job-progress-fill" :class="meterClass(pctValue(card.latest.disk_used, card.latest.disk_total))" :style="{ width: `${pctValue(card.latest.disk_used, card.latest.disk_total)}%` }"></div>
                </div>
                <small>{{ formatBytes(card.latest.disk_used) }} / {{ formatBytes(card.latest.disk_total) }}</small>
              </div>
            </div>

            <div class="sov-stats">
              <div class="sov-stat">
                <span>Users</span>
                <b>AWG {{ card.latest.awg_peers ?? 0 }} · {{ card.latest.awg_online ?? 0 }} online</b>
                <small>Xray {{ card.latest.xray_clients ?? 0 }} clients</small>
              </div>
              <div class="sov-stat">
                <span>VPN traffic</span>
                <b>↓ {{ formatBytes(card.latest.awg_tx) }} · ↑ {{ formatBytes(card.latest.awg_rx) }}</b>
                <small>client download / upload</small>
              </div>
              <div class="sov-stat">
                <span>Host network</span>
                <b>RX {{ formatBytes(card.latest.net_rx) }} · TX {{ formatBytes(card.latest.net_tx) }}</b>
                <small>cumulative</small>
              </div>
            </div>

            <div class="sov-services">
              <span
                v-for="svc in serviceEntries(card.latest)"
                :key="svc.id"
                class="sov-chip"
                :class="serviceClass(svc)"
                :title="`${svc.container || ''} · ${svc.status || svc.health || ''}`"
              >
                <i></i>{{ svc.label }}
              </span>
              <span v-if="!serviceEntries(card.latest).length" class="muted">No service data</span>
            </div>
          </template>
          <div v-else class="empty sov-empty">
            <AppIcon name="clock" :size="16" /> Waiting for tracker sample…
          </div>

          <footer class="sov-card-foot">
            <span class="muted">
              {{ card.server.last_seen ? `Last seen ${relTime(card.server.last_seen)}` : (card.server.tracker_error || card.server.last_error || "Not collected yet") }}
            </span>
            <button type="button" class="ghost-btn small" @click="openServer(card.server.id)">
              <AppIcon name="external" :size="13" /> Open
            </button>
          </footer>
        </article>
      </div>
    </section>
    </template>

    <template v-else-if="data && summary && series">
      <section class="kpis" aria-label="Summary">
        <article class="card kpi kpi-primary">
          <div class="kpi-top"><span class="kpi-label">Online now</span><AppIcon name="wifi" :size="18" /></div>
          <div class="kpi-value">{{ formatNumber(summary.online) }}</div>
          <div class="kpi-sub">handshake within {{ Math.round((server?.online_window || 300) / 60) }} min</div>
        </article>
        <article class="card kpi">
          <div class="kpi-top"><span class="kpi-label">Active today</span><AppIcon name="activity" :size="17" /></div>
          <div class="kpi-value">{{ formatNumber(summary.active_24h) }}</div>
          <div class="kpi-sub">last 24 hours</div>
        </article>
        <article class="card kpi">
          <div class="kpi-top"><span class="kpi-label">Active in 30 days</span><AppIcon name="users" :size="17" /></div>
          <div class="kpi-value">{{ formatNumber(summary.active_30d) }}</div>
          <div class="kpi-sub">monthly active peers</div>
        </article>
        <article class="card kpi">
          <div class="kpi-top"><span class="kpi-label">Configured peers</span><AppIcon name="key" :size="17" /></div>
          <div class="kpi-value">{{ formatNumber(summary.total_peers) }}</div>
          <div class="kpi-sub">{{ (server?.containers || []).join(", ") || "on server" }}</div>
        </article>
        <article class="card kpi">
          <div class="kpi-top"><span class="kpi-label">Total traffic</span><AppIcon name="network" :size="17" /></div>
          <div class="split-value">
            <span class="dl"><span class="arrow">↓</span> <b>{{ formatBytes(summary.download_total) }}</b></span>
            <span class="up"><span class="arrow">↑</span> <b>{{ formatBytes(summary.upload_total) }}</b></span>
          </div>
          <div class="kpi-sub">download / upload since peer creation</div>
        </article>
        <article class="card kpi">
          <div class="kpi-top"><span class="kpi-label">Throughput now</span><AppIcon name="zap" :size="17" /></div>
          <div class="split-value">
            <span class="dl"><span class="arrow">↓</span> <b>{{ formatBytes(summary.download_rate, true) }}</b></span>
            <span class="up"><span class="arrow">↑</span> <b>{{ formatBytes(summary.upload_rate, true) }}</b></span>
          </div>
          <div class="kpi-sub">current download / upload rate</div>
        </article>
      </section>

      <section class="charts">
        <article class="card chart-card">
          <header class="card-head">
            <div><h2>Active peers</h2><p>Average online peers per bucket</p></div>
            <span class="legend"><i class="legend-dot online"></i> online</span>
          </header>
          <LineChart
            :timestamps="series.timestamps"
            :range-key="data.range.key"
            :series="[{ name: 'Online peers', values: series.online, color: chartColors.online, area: true }]"
            aria-label="Online peers over time"
            integer
            :y-format="(v) => String(Math.round(v))"
            :value-format="(v) => `${Math.round(v * 100) / 100} peers`"
          />
        </article>
        <article class="card chart-card">
          <header class="card-head">
            <div><h2>Traffic throughput</h2><p>Bytes per second on the AWG interface</p></div>
            <div class="legend-group">
              <span class="legend"><i class="legend-dot dl"></i> download</span>
              <span class="legend"><i class="legend-dot up"></i> upload</span>
            </div>
          </header>
          <LineChart
            :timestamps="series.timestamps"
            :range-key="data.range.key"
            :series="[
              { name: 'Download', values: series.download_rate, color: chartColors.download, area: true },
              { name: 'Upload', values: series.upload_rate, color: chartColors.upload, area: true },
            ]"
            aria-label="Traffic throughput over time"
            binary
            :y-format="(v) => formatBytes(v, true)"
            :value-format="(v) => formatBytes(v, true)"
          />
        </article>
      </section>

      <section class="lower">
        <article class="card table-card">
          <header class="card-head">
            <div>
              <h2>Users</h2>
              <p>
                {{ data.peers.length }} user{{ data.peers.length === 1 ? "" : "s" }} ·
                {{ data.peers.filter((p) => p.online).length }} online · per-user traffic and last seen
              </p>
            </div>
          </header>
          <div class="table-wrap">
            <table class="peers-table">
              <thead>
                <tr>
                  <th>User</th>
                  <th>Status</th>
                  <th>Endpoint</th>
                  <th>Last seen</th>
                  <th class="num">Download</th>
                  <th class="num">Upload</th>
                  <th>Traffic</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="!data.peers.length">
                  <td colspan="7" class="empty">No configured users or peers found</td>
                </tr>
                <tr v-for="p in data.peers" :key="p.id" :title="`Peer ID: ${p.id}…`">
                  <td>
                    <div class="peer-cell">
                      <div class="peer-avatar" :class="{ 'is-online': p.online }">{{ initials(p.alias ? p.name : p.ip.split('.').pop()) }}</div>
                      <div>
                        <div class="peer-name" :title="`Name source: ${p.name_source}`">{{ p.name }}</div>
                        <div class="peer-ip">{{ p.ip }}<template v-if="p.container"> · {{ p.container }}</template></div>
                      </div>
                    </div>
                  </td>
                  <td><span class="badge" :class="p.online ? 'online' : 'offline'">{{ p.online ? "Online" : "Offline" }}</span></td>
                  <td><span v-if="p.endpoint" class="mono">{{ p.endpoint }}</span><span v-else class="muted">—</span></td>
                  <td class="handshake-cell">
                    <template v-if="p.last_active || p.last_handshake">
                      <span :title="fullDate(p.last_active || p.last_handshake)">{{ relTime(p.last_active || p.last_handshake) }}</span>
                      <small>{{ fullDate(p.last_active || p.last_handshake) }}</small>
                    </template>
                    <span v-else class="muted">Never</span>
                  </td>
                  <td class="num">
                    <div class="traffic-cell">
                      <span class="total dl-total">↓ {{ formatBytes(p.download_total) }}</span>
                      <span class="rate">{{ formatBytes(p.download_rate, true) }}</span>
                    </div>
                  </td>
                  <td class="num">
                    <div class="traffic-cell">
                      <span class="total up-total">↑ {{ formatBytes(p.upload_total) }}</span>
                      <span class="rate">{{ formatBytes(p.upload_rate, true) }}</span>
                    </div>
                  </td>
                  <td><Sparkline :values="p.sparkline" /></td>
                </tr>
              </tbody>
            </table>
          </div>
        </article>

        <article class="card events-card">
          <header class="card-head">
            <div><h2>Recent activity</h2><p>Connect / disconnect events</p></div>
          </header>
          <div v-if="!data.events.length" class="empty">No events yet</div>
          <div v-else class="events-list">
            <div v-for="(ev, i) in data.events" :key="i" class="event-item">
              <div class="event-icon" :class="ev.type">
                <AppIcon :name="ev.type === 'connect' ? 'upload' : 'download'" :size="15" />
              </div>
              <div class="event-body">
                <div class="event-title">{{ ev.name }} {{ ev.type === "connect" ? "connected" : "disconnected" }}</div>
                <div class="event-meta"><span class="mono">{{ ev.endpoint || ev.ip || "—" }}</span><span>{{ relTime(ev.ts) }}</span></div>
              </div>
            </div>
          </div>
        </article>
      </section>
    </template>
    <div v-else class="card empty-card">Waiting for activity data…</div>
    <footer v-if="overviewTab === 'activity'" class="footer">{{ footer }}</footer>
    </template>
  </div>
</template>
