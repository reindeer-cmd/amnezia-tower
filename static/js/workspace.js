/* Server workspace: sidebar view switching, server dashboard, settings, provisioning. */
import { api, esc, showToast, statusBadge, healthBadge, serviceIcon } from "./api.js";
import { state, $ } from "./state.js";
import { renderServices } from "./services.js";
import { renderUsers } from "./users.js";
import { refreshJobs, activeJobFor, waitForJob } from "./jobs.js";

function fmtBytes(value) {
  if (value == null) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return (i === 0 ? v.toFixed(0) : v.toFixed(1)) + " " + units[i];
}

function fmtUptime(seconds) {
  if (seconds == null) return "—";
  let s = Math.max(0, Math.floor(Number(seconds) || 0));
  const d = Math.floor(s / 86400); s %= 86400;
  const h = Math.floor(s / 3600); s %= 3600;
  const m = Math.floor(s / 60);
  if (d) return d + "d " + h + "h";
  if (h) return h + "h " + m + "m";
  return m + "m";
}

function pct(used, total) {
  if (!total || used == null) return "—";
  return Math.round((Number(used) / Number(total)) * 100) + "%";
}

function sparkline(values) {
  const nums = (values || []).filter((v) => typeof v === "number" && Number.isFinite(v));
  if (nums.length < 2) return '<div class="history-empty">Not enough samples yet</div>';
  const width = 420, height = 64;
  const min = Math.min(...nums), max = Math.max(...nums), span = (max - min) || 1;
  const pts = nums.map((v, i) => {
    const x = (i / (nums.length - 1)) * width;
    const y = height - 5 - ((v - min) / span) * (height - 10);
    return x.toFixed(1) + "," + y.toFixed(1);
  }).join(" ");
  return '<svg class="sparkline" viewBox="0 0 ' + width + " " + height + '" preserveAspectRatio="none">' +
    '<polyline fill="none" stroke="currentColor" stroke-width="2.2" vector-effect="non-scaling-stroke" points="' + pts + '"/></svg>';
}

function renderHistoryCard() {
  const hist = state.history;
  const latest = hist && hist.latest;
  if (!hist || !latest) {
    return '<article class="card history-card"><header class="card-head"><div><h3>Server history</h3>' +
      '<p>Collected by the tower panel over SSH</p></div></header>' +
      '<div class="history-empty">No history collected yet — the tracker runs shortly after startup.</div></article>';
  }
  const series = hist.series || [];
  const loadValues = series.map((p) => p.load1);
  const memValues = series.map((p) => p.mem_total ? (p.mem_used / p.mem_total) * 100 : null);
  const diskValues = series.map((p) => p.disk_total ? (p.disk_used / p.disk_total) * 100 : null);
  const online = latest.reachable ? '<span class="badge online">Reachable</span>' : '<span class="badge offline">Unreachable</span>';
  const error = latest.error ? '<div class="server-error">' + esc(latest.error) + "</div>" : "";
  return '<article class="card history-card">' +
    '<header class="card-head"><div><h3>Server history</h3><p>Collected by the tower panel · last 24h · ' + hist.sample_count + ' samples</p></div>' + online + "</header>" +
    error +
    '<div class="history-metrics">' +
    '<div><span class="k">Host</span><b>' + esc(latest.hostname || "—") + '</b><small>' + esc(latest.os_name || "") + "</small></div>" +
    '<div><span class="k">Uptime</span><b>' + esc(fmtUptime(latest.uptime_s)) + "</b></div>" +
    '<div><span class="k">Load (1m)</span><b>' + (latest.load1 == null ? "—" : Number(latest.load1).toFixed(2)) + '</b><small>' + esc(latest.cpu_count ? latest.cpu_count + " CPUs" : "") + "</small></div>" +
    '<div><span class="k">Memory</span><b>' + fmtBytes(latest.mem_used) + ' / ' + fmtBytes(latest.mem_total) + "</b><small>" + pct(latest.mem_used, latest.mem_total) + " used</small></div>" +
    '<div><span class="k">Disk /</span><b>' + fmtBytes(latest.disk_used) + ' / ' + fmtBytes(latest.disk_total) + "</b><small>" + pct(latest.disk_used, latest.disk_total) + " used</small></div>" +
    '<div><span class="k">Network total</span><b>RX ' + fmtBytes(latest.net_rx) + ' · TX ' + fmtBytes(latest.net_tx) + "</b></div>" +
    '<div><span class="k">Containers</span><b>' + latest.docker_running + " / " + latest.docker_total + ' running</b></div>' +
    '<div><span class="k">VPN users seen</span><b>AWG ' + latest.awg_peers + " (" + latest.awg_online + ' online) · Xray ' + latest.xray_clients + "</b></div>" +
    '<div><span class="k">SSH latency</span><b>' + (latest.latency_ms == null ? "—" : Number(latest.latency_ms).toFixed(0) + " ms") + "</b></div>" +
    '<div><span class="k">Last collected</span><b>' + esc(new Date(latest.ts * 1000).toLocaleString()) + "</b></div>" +
    "</div>" +
    '<div class="history-charts">' +
    '<div class="history-chart"><span>Load 1m</span>' + sparkline(loadValues) + "</div>" +
    '<div class="history-chart"><span>Memory %</span>' + sparkline(memValues) + "</div>" +
    '<div class="history-chart"><span>Disk %</span>' + sparkline(diskValues) + "</div>" +
    "</div></article>";
}

export function showView(view) {
  state.view = view;
  const views = { activity: "view-activity", servers: "view-servers", "panel-users": "view-panel-users", server: "view-server" };
  Object.entries(views).forEach(([key, id]) => {
    const el = $(id);
    if (el) el.classList.toggle("hidden", key !== view);
  });
  document.querySelectorAll("[data-nav]").forEach((b) => {
    b.classList.toggle("is-active", b.getAttribute("data-nav") === view);
  });
  const isActivity = view === "activity";
  document.body.classList.toggle("is-activity-view", isActivity);
  const range = $("range-controls");
  const refreshSelect = $("refresh-select");
  if (range) range.style.display = isActivity ? "" : "none";
  if (refreshSelect) refreshSelect.style.display = isActivity ? "" : "none";
  const title = $("page-title");
  if (title) title.textContent = isActivity ? "Amnezia VPN Activity" :
    (view === "servers" ? "All servers" : (view === "panel-users" ? "Users" : "Server workspace"));
  if (view === "servers" && state.loadServers) state.loadServers();
  if (view === "servers" && state.loadDatabaseInfo) state.loadDatabaseInfo();
  if (view === "panel-users" && state.loadPanelUsers) state.loadPanelUsers();
  if (view === "activity" && state.loadActivity) state.loadActivity();
  const sidebar = $("sidebar");
  if (sidebar) sidebar.classList.remove("open");
}

function renderSidebarServers() {
  const wrap = $("sidebar-servers");
  if (!wrap) return;
  if (!state.servers.length) {
    wrap.innerHTML = '<div class="sidebar-empty">No servers yet.<br>Click + to add one.</div>';
    return;
  }
  wrap.innerHTML = state.servers.map((s) => {
    const active = state.selectedServerId === s.id && state.view === "server";
    const online = s.last_seen ? !!s.tracker_reachable : s.last_status === "ok";
    return '<button type="button" class="side-server' + (active ? " is-active" : "") + '" data-server-id="' + s.id + '">' +
      '<span class="side-dot ' + (online ? "on" : "off") + '"></span>' +
      '<span class="side-server-text"><b>' + esc(s.name) + '</b><small class="mono">' + esc(s.ssh_host) + "</small></span>" +
      "</button>";
  }).join("");
}
state.renderSidebarServers = renderSidebarServers;

export async function openServer(serverId, tab) {
  state.selectedServerId = Number(serverId);
  state.wsTab = tab || state.wsTab || "dashboard";
  showView("server");
  renderSidebarServers();
  await refreshWorkspace();
}

export async function refreshWorkspace() {
  const id = state.selectedServerId;
  if (!id) return;
  const header = $("ws-server-name");
  if (header && !state.detail) header.textContent = "Loading server…";
  showWorkspaceLoading();
  try {
    const [detailResp, servicesResp, historyResp] = await Promise.all([
      api("/api/servers/" + id),
      api("/api/servers/" + id + "/services"),
      api("/api/servers/" + id + "/history?range=24h").catch(() => null),
    ]);
    state.detail = detailResp.detail;
    state.services = servicesResp;
    state.history = historyResp;
    renderWorkspace();
  } catch (err) {
    const name = $("ws-server-name");
    if (name) name.textContent = "Connection failed";
    $("ws-panel-dashboard").innerHTML = '<div class="card empty-card server-error">Failed to load server: ' + esc(err.message) + "</div>";
    showToast("Failed to load server: " + err.message, "err");
  }
}

function showWorkspaceLoading() {
  ["dashboard", "services", "users", "settings"].forEach((p) => {
    const panel = $("ws-panel-" + p);
    if (panel && p !== "users") panel.innerHTML = '<div class="card empty-card">Loading server over SSH…</div>';
  });
  const summary = $("server-summary");
  if (summary && !summary.textContent) summary.innerHTML = '<div class="empty">Loading server over SSH…</div>';
}

function renderWsHeader() {
  const d = state.detail;
  if (!d) return;
  const s = d.server || {};
  $("ws-server-name").textContent = s.name || "Server";
  $("ws-server-host").textContent = (s.ssh_user || "root") + "@" + (s.ssh_host || "") + ":" + (s.ssh_port || 22) +
    " · " + (d.docker_version ? "Docker " + d.docker_version : (d.docker_installed ? "Docker installed" : "Docker missing"));
  const x = d.xray || {};
  $("ws-status").innerHTML = '<span class="proto-badge"><span class="proto-label">AWG</span>' +
    statusBadge(d.status, d.error, "AWG missing") + '</span><span class="proto-badge"><span class="proto-label">Xray</span>' +
    statusBadge(x.status || "unknown", x.error, "Xray missing") + "</span>";
}

function renderDashboard() {
  const wrap = $("ws-panel-dashboard");
  const d = state.detail || {};
  const svcData = state.services || {};
  const services = svcData.services || {};
  const x = d.xray || {};
  const s = d.server || {};
  const cf = (services.cloudflare && services.cloudflare.config) || {};
  const awgUsers = (d.users || []).length;
  const xrayUsers = (x.users || []).length;
  const serviceCards = (svcData.order || []).map((id) => {
    const svc = services[id];
    if (!svc) return "";
    return '<button type="button" class="dash-service" data-dash-service="' + esc(id) + '">' +
      '<span class="service-icon small">' + esc(serviceIcon(id)) + "</span>" +
      "<span><b>" + esc(svc.label) + "</b><small>" + esc(svc.container || "") + "</small></span>" +
      healthBadge(svc) + "</button>";
  }).join("");
  wrap.innerHTML =
    '<div class="kpis dashboard-kpis">' +
    '<article class="card kpi"><div class="kpi-label">AWG users</div><div class="kpi-value">' + awgUsers + '</div><div class="kpi-sub">' + (d.listen_port ? "UDP " + esc(d.listen_port) : "not installed") + "</div></article>" +
    '<article class="card kpi"><div class="kpi-label">Xray users</div><div class="kpi-value">' + xrayUsers + '</div><div class="kpi-sub">' + (x.ok ? (cf.enabled && cf.config_ready ? "Cloudflare Worker" : "VLESS + REALITY") : "not installed") + "</div></article>" +
    '<article class="card kpi"><div class="kpi-label">Services running</div><div class="kpi-value">' +
    (svcData.order || []).filter((id) => services[id] && services[id].running).length + " / " + (svcData.order || []).length +
    '</div><div class="kpi-sub">AWS · Xray · DNS · Proxy · CF</div></article>' +
    '<article class="card kpi"><div class="kpi-label">SSH host</div><div class="kpi-value small-value mono">' + esc(s.ssh_host || "—") + '</div><div class="kpi-sub mono">' + esc((s.ssh_user || "root") + "@" + (s.ssh_port || 22)) + "</div></article>" +
    "</div>" +
    '<div class="dash-grid">' +
    '<article class="card dash-card"><header class="card-head"><div><h3>Services</h3><p>Click a service to manage it</p></div>' +
    '<button type="button" class="ghost-btn small" data-dash-goto="services">Open services</button></header>' +
    '<div class="dash-services">' + serviceCards + "</div></article>" +
    '<article class="card dash-card"><header class="card-head"><div><h3>Users &amp; configs</h3><p>Quick access to VPN users</p></div>' +
    '<button type="button" class="ghost-btn small" data-dash-goto="users">Manage users</button></header>' +
    '<div class="dash-user-summary"><div><span>AmneziaWG</span><b>' + awgUsers + ' users</b></div><div><span>Xray</span><b>' + xrayUsers +
    ' users</b></div><div><span>Xray endpoint</span><b class="mono">' +
    esc(cf.enabled && cf.config_ready ? (cf.worker_host || "Cloudflare Worker") : ((x.endpoint_host || s.ssh_host || "—") + ":" + (x.port || 443))) +
    "</b></div></div></article>" +
    "</div>" + renderHistoryCard();
  wrap.querySelectorAll("[data-dash-goto]").forEach((b) => b.addEventListener("click", () => switchWsTab(b.getAttribute("data-dash-goto"))));
  wrap.querySelectorAll("[data-dash-service]").forEach((b) => b.addEventListener("click", () => {
    state.selectedService = b.getAttribute("data-dash-service");
    switchWsTab("services");
    renderServices();
  }));
}

function renderSettings() {
  const wrap = $("ws-panel-settings");
  const d = state.detail || {};
  const s = d.server || {};
  const x = d.xray || {};
  wrap.innerHTML =
    '<div class="settings-grid">' +
    '<article class="card settings-card"><header class="card-head"><div><h3>Server connection</h3><p>SSH and endpoint settings</p></div></header>' +
    '<div class="summary-grid">' +
    '<div><span class="k">SSH</span><b class="mono">' + esc(s.ssh_user) + "@" + esc(s.ssh_host) + ":" + esc(s.ssh_port) + "</b></div>" +
    '<div><span class="k">AWG container</span><b class="mono">' + esc(s.container || "—") + "</b></div>" +
    '<div><span class="k">Xray container</span><b class="mono">' + esc(s.xray_container || "amnezia-xray") + "</b></div>" +
    '<div><span class="k">AWG endpoint override</span><b class="mono">' + esc((s.client_endpoint_host || "—") + (s.client_endpoint_port ? ":" + s.client_endpoint_port : "")) + "</b></div>" +
    '<div><span class="k">Xray endpoint override</span><b class="mono">' + esc((s.xray_client_endpoint_host || "—") + (s.xray_client_endpoint_port ? ":" + s.xray_client_endpoint_port : "")) + "</b></div>" +
    '<div><span class="k">Client DNS</span><b class="mono">' + esc(s.client_dns || "—") + "</b></div>" +
    "</div>" +
    '<div class="settings-actions"><button type="button" class="primary-btn small" id="ws-edit-server-btn">Edit server settings</button>' +
    '<button type="button" class="ghost-btn small danger" id="ws-delete-server-btn">Delete server</button></div>' +
    "</article>" +
    '<article class="card settings-card"><header class="card-head"><div><h3>Provision / repair services</h3><p>Install or reconfigure selected components on this server</p></div></header>' +
    '<div class="provision-box">' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-awg" checked> AmneziaWG core</label>' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-xray" checked> Xray core (VLESS + REALITY)</label>' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-dns" checked> Amnezia DNS</label>' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-mt"> Telegram MTProxy</label>' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-cloudflare" checked> Sync Cloudflare origin</label>' +
    '<label class="check-label"><input type="checkbox" id="ws-prov-deploy-cf"> Also deploy Cloudflare Worker via API</label>' +
    "</div>" +
    '<div class="settings-actions"><button type="button" class="primary-btn small" id="ws-run-provision-btn">Provision selected services</button></div>' +
    '<div id="ws-provision-result" class="hint"></div>' +
    "</article>" +
    "</div>";
  const serverLock = activeJobFor("server", String(state.selectedServerId));
  if (serverLock) {
    const note = document.createElement("div");
    note.className = "job-progress-wrap";
    note.innerHTML = '<span class="badge warn">Server locked · ' + esc(serverLock.message || serverLock.action) + '</span>' +
      '<div class="job-progress"><div class="job-progress-fill" style="width:' + Math.max(0, Math.min(100, Number(serverLock.progress) || 0)) + '%"></div></div>';
    wrap.prepend(note);
  }
  $("ws-edit-server-btn").addEventListener("click", () => { if (state.openServerModal) state.openServerModal(s); });
  $("ws-delete-server-btn").addEventListener("click", async () => {
    if (!confirm('Delete server "' + (s.name || "server") + '" from the dashboard? Remote services are not touched.')) return;
    try {
      await api("/api/servers/" + state.selectedServerId, { method: "DELETE" });
      showToast("Server removed");
      state.selectedServerId = null;
      if (state.loadServers) await state.loadServers();
      showView("servers");
    } catch (err) { showToast("Delete failed: " + err.message, "err"); }
  });
  $("ws-run-provision-btn").addEventListener("click", runProvisionFromSettings);
  if (serverLock) {
    ["ws-edit-server-btn", "ws-delete-server-btn", "ws-run-provision-btn"].forEach((bid) => {
      const b = $(bid); if (b) b.disabled = true;
    });
  }
}

function selectedProvisionServices() {
  const map = {
    awg: "ws-prov-awg", xray: "ws-prov-xray", dns: "ws-prov-dns",
    telegram_mt: "ws-prov-mt", cloudflare: "ws-prov-cloudflare",
  };
  return Object.entries(map).filter(([, id]) => $(id) && $(id).checked).map(([svc]) => svc);
}

async function runProvisionFromSettings() {
  const id = state.selectedServerId;
  const services = selectedProvisionServices();
  if (!services.length) { showToast("Select at least one service", "warn"); return; }
  const btn = $("ws-run-provision-btn");
  const box = $("ws-provision-result");
  const deploy = $("ws-prov-deploy-cf") && $("ws-prov-deploy-cf").checked;
  btn.disabled = true;
  btn.textContent = "Provisioning…";
  box.textContent = "Starting background provisioning job…";
  try {
    const resp = await api("/api/servers/" + id + "/provision", { method: "POST", body: { services, deploy_cloudflare: deploy } });
    const job = resp.job;
    box.textContent = "Job #" + job.id + " running — progress is shown in the Jobs tray; this server is locked until done.";
    await refreshJobs();
    const done = await waitForJob(job.id, 600000);
    await refreshJobs();
    if (done.status !== "success") {
      box.textContent = done.error || "Provisioning failed";
      showToast("Provisioning failed: " + (done.error || ""), "err");
      return;
    }
    const result = (done.result && done.result.results) || {};
    const lines = Object.entries(result).map(([svc, r]) =>
      (r.ok ? "✓ " : (r.skipped ? "– " : "✗ ")) + svc + ": " + (r.message || r.error || "")
    );
    box.innerHTML = lines.map(esc).join("<br>");
    showToast((done.result && done.result.ok) ? "Provisioning completed" : "Provisioning finished with issues",
      (done.result && done.result.ok) ? "ok" : "warn");
    await refreshWorkspace();
    if (state.loadServers) state.loadServers();
  } catch (err) {
    box.textContent = err.message;
    showToast("Provisioning failed: " + err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Provision selected services";
  }
}

function renderWorkspace() {
  renderWsHeader();
  renderDashboard();
  renderServices();
  renderUsers(state.detail);
  renderSettings();
  switchWsTab(state.wsTab || "dashboard", true);
}

export function switchWsTab(tab, force) {
  state.wsTab = tab;
  document.querySelectorAll(".ws-tab").forEach((b) => {
    b.classList.toggle("is-active", b.getAttribute("data-ws-tab") === tab);
  });
  ["dashboard", "services", "users", "settings"].forEach((name) => {
    const p = $("ws-panel-" + name);
    if (p) p.classList.toggle("hidden", name !== tab);
  });
}

export function initWorkspace() {
  document.querySelectorAll("[data-nav]").forEach((b) => {
    b.addEventListener("click", () => {
      const nav = b.getAttribute("data-nav");
      if (nav === "servers") showView("servers");
      else if (nav === "panel-users") showView("panel-users");
      else showView("activity");
    });
  });
  const sidebar = $("sidebar");
  if ($("sidebar-toggle")) $("sidebar-toggle").addEventListener("click", () => sidebar.classList.toggle("open"));
  $("ws-back-btn").addEventListener("click", () => showView("servers"));
  $("ws-refresh-btn").addEventListener("click", () => refreshWorkspace());
  $("ws-provision-btn").addEventListener("click", () => {
    switchWsTab("settings");
    const btn = $("ws-run-provision-btn");
    if (btn) btn.focus();
  });
  document.querySelectorAll(".ws-tab").forEach((b) => {
    b.addEventListener("click", () => switchWsTab(b.getAttribute("data-ws-tab")));
  });
  state.refreshWorkspace = refreshWorkspace;
  state.switchWsTab = switchWsTab;
  state.showView = showView;
  state.openServer = openServer;
  state.renderSidebarServers = renderSidebarServers;
}
