/* Server list, sidebar rendering, add/edit server modal + fresh-server provisioning. */
import { api, esc, showToast, statusBadge, shortKey, serviceIcon } from "./api.js";
import { state, $ } from "./state.js";
import { openServer, refreshWorkspace, showView } from "./workspace.js";
import { refreshJobs, activeJobFor, waitForJob } from "./jobs.js";

function serverCard(s) {
  const port = s.detected_port || s.client_endpoint_port || "—";
  const endpoint = s.client_endpoint_host
    ? s.client_endpoint_host + ":" + (s.client_endpoint_port || port)
    : (s.ssh_host + ":" + port);
  const trackerBadge = s.last_seen
    ? (s.tracker_reachable
      ? '<span class="badge online" title="Last collected">Online</span>'
      : '<span class="badge offline" title="' + esc(s.tracker_error || "Unreachable") + '">Offline</span>')
    : "";
  return '<article class="card server-card" data-id="' + s.id + '">' +
    '<header class="server-head"><div><h3>' + esc(s.name) + '</h3>' +
    '<div class="server-host mono">' + esc(s.ssh_user) + "@" + esc(s.ssh_host) + ":" + esc(s.ssh_port) + "</div></div>" +
    '<div class="server-head-badges">' + trackerBadge + statusBadge(s.last_status, s.last_error, "AWG not installed") + "</div></header>" +
    '<div class="server-grid">' +
    '<div><span class="k">AWG container</span><b class="mono">' + esc(s.container) + "</b></div>" +
    '<div><span class="k">AWG port</span><b class="mono">' + esc(port) + "</b></div>" +
    '<div><span class="k">AWG endpoint</span><b class="mono">' + esc(endpoint) + "</b></div>" +
    '<div><span class="k">Server public key</span><b class="mono">' + esc(shortKey(s.server_public_key)) + "</b></div>" +
    "</div>" +
    (s.last_error ? '<div class="server-error">' + esc(s.last_error) + "</div>" : "") +
    '<footer class="server-actions">' +
    '<button class="primary-btn small" data-action="open-server" data-id="' + s.id + '">Open</button>' +
    '<button class="ghost-btn small" data-action="manage-users" data-id="' + s.id + '">Users &amp; configs</button>' +
    '<button class="ghost-btn small" data-action="probe-server" data-id="' + s.id + '">Refresh</button>' +
    '<button class="ghost-btn small" data-action="edit-server" data-id="' + s.id + '">Edit</button>' +
    '<button class="ghost-btn small danger" data-action="delete-server" data-id="' + s.id + '">Delete</button>' +
    "</footer></article>";
}

function renderServers() {
  const grid = $("servers-grid");
  if (!grid) return;
  if (!state.servers.length) {
    grid.innerHTML = '<div class="card empty-card">No servers yet. Click <b>+ Add server</b> to connect over SSH.</div>';
    return;
  }
  grid.innerHTML = state.servers.map(serverCard).join("");
  state.servers.forEach((s) => {
    const job = activeJobFor("server", String(s.id));
    if (!job) return;
    const card = grid.querySelector('[data-id="' + s.id + '"]');
    if (!card) return;
    card.classList.add("is-locked");
    const note = document.createElement("div");
    note.className = "job-progress-wrap";
    note.innerHTML = '<span class="badge warn">Server locked · ' + esc(job.message || job.action) + '</span>' +
      '<div class="job-progress small"><div class="job-progress-fill" style="width:' + Math.max(0, Math.min(100, Number(job.progress) || 0)) + '%"></div></div>';
    card.querySelector(".server-grid")?.before(note);
    card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  });
}

export async function loadServers() {
  try {
    const data = await api("/api/servers");
    state.servers = data.servers || [];
    renderServers();
    if (state.renderSidebarServers) state.renderSidebarServers();
  } catch (err) {
    const grid = $("servers-grid");
    if (grid) grid.innerHTML = '<div class="card empty-card">Failed to load servers: ' + esc(err.message) + "</div>";
  }
}

function populateServerModal(server) {
  const set = (id, val) => { const el = $(id); if (el) el.value = val == null ? "" : val; };
  set("srv-name", server ? (server.name || "") : "");
  set("srv-host", server ? (server.ssh_host || "") : "");
  set("srv-port", server ? (server.ssh_port || 22) : 22);
  set("srv-user", server ? (server.ssh_user || "root") : "root");
  set("srv-password", "");
  $("srv-password").placeholder = server ? "Leave empty to keep current password" : "SSH password";
  set("srv-container", server ? (server.container || "amnezia-awg2") : "amnezia-awg2");
  set("srv-endpoint-host", server ? (server.client_endpoint_host || "") : "");
  set("srv-endpoint-port", server ? (server.client_endpoint_port || "") : "");
  set("srv-xray-container", server ? (server.xray_container || "amnezia-xray") : "amnezia-xray");
  set("srv-xray-endpoint-host", server ? (server.xray_client_endpoint_host || "") : "");
  set("srv-xray-endpoint-port", server ? (server.xray_client_endpoint_port || "") : "");
  set("srv-dns", server ? (server.client_dns || "1.1.1.1, 8.8.8.8") : "1.1.1.1, 8.8.8.8");
  const box = $("srv-provision-box");
  if (box) box.classList.toggle("hidden", !!server);
  ["prov-awg", "prov-xray", "prov-dns", "prov-mt", "prov-cloudflare"].forEach((id) => {
    const el = $(id); if (el) el.checked = true;
  });
}

export function openServerModal(server) {
  state.editingServerId = server ? server.id : null;
  $("server-modal-title").textContent = server ? "Edit server" : "Add server";
  populateServerModal(server || null);
  $("server-form-error").classList.add("hidden");
  $("server-save-btn").disabled = false;
  $("server-save-btn").textContent = server ? "Test & save" : "Test, save & provision";
  $("server-modal").classList.remove("hidden");
  $("srv-name").focus();
}

function closeServerModal() { $("server-modal").classList.add("hidden"); }

function provisionSelection() {
  const pairs = [
    ["awg", "prov-awg"], ["xray", "prov-xray"], ["dns", "prov-dns"],
    ["telegram_mt", "prov-mt"], ["cloudflare", "prov-cloudflare"],
  ];
  return pairs.filter(([, id]) => $(id) && $(id).checked).map(([svc]) => svc);
}

async function submitServerForm(event) {
  event.preventDefault();
  const errEl = $("server-form-error");
  errEl.classList.add("hidden");
  const id = state.editingServerId;
  const body = {
    name: $("srv-name").value.trim(),
    ssh_host: $("srv-host").value.trim(),
    ssh_port: Number($("srv-port").value) || 22,
    ssh_user: $("srv-user").value.trim(),
    container: $("srv-container").value.trim() || "amnezia-awg2",
    client_endpoint_host: $("srv-endpoint-host").value.trim(),
    client_endpoint_port: $("srv-endpoint-port").value ? Number($("srv-endpoint-port").value) : null,
    xray_container: $("srv-xray-container").value.trim() || "amnezia-xray",
    xray_client_endpoint_host: $("srv-xray-endpoint-host").value.trim(),
    xray_client_endpoint_port: $("srv-xray-endpoint-port").value ? Number($("srv-xray-endpoint-port").value) : null,
    client_dns: $("srv-dns").value.trim(),
  };
  const pass = $("srv-password").value;
  if (pass) body.ssh_password = pass;
  const btn = $("server-save-btn");
  btn.disabled = true;
  btn.textContent = "Testing SSH…";
  try {
    let resp;
    if (id) {
      resp = await api("/api/servers/" + id, { method: "PATCH", body });
      if (resp.job) {
        await refreshJobs();
        const done = await waitForJob(resp.job.id, 120000);
        await refreshJobs();
        if (done.status !== "success") throw new Error(done.error || "Server update failed");
        resp = done.result || {};
      }
    } else {
      if (!pass) throw new Error("SSH password is required for a new server");
      resp = await api("/api/servers", { method: "POST", body });
      if (resp.job) {
        await refreshJobs();
        const done = await waitForJob(resp.job.id, 120000);
        await refreshJobs();
        if (done.status !== "success") throw new Error(done.error || "Server creation failed");
        resp = done.result || {};
      }
    }
    const serverId = (resp.server && resp.server.id) || (resp.detail && resp.detail.server && resp.detail.server.id) || id;
    if (!id) {
      const services = provisionSelection();
      if (services.length && serverId) {
        btn.textContent = "Provisioning services on fresh server…";
        try {
          const res = await api("/api/servers/" + serverId + "/provision", {
            method: "POST", body: { services, deploy_cloudflare: false },
          });
          await refreshJobs();
          const done = await waitForJob(res.job.id, 900000);
          if (done.status !== "success") {
            showToast("Provisioning failed: " + (done.error || "unknown error"), "err");
          } else {
            const results = (done.result && done.result.results) || {};
            const failed = Object.entries(results).filter(([, r]) => !r.ok && !r.skipped);
            if (failed.length) {
              showToast("Provisioned with " + failed.length + " issue(s): " + failed.map(([k, r]) => k + ": " + (r.error || r.message || "")).join("; ").slice(0, 260), "warn");
            } else {
              showToast("Fresh server provisioned");
            }
          }
        } catch (err) {
          showToast("Server saved, but provisioning failed: " + err.message, "err");
        }
      } else {
        showToast("Server added");
      }
      closeServerModal();
      await loadServers();
      await openServer(serverId, "dashboard");
    } else {
      showToast("Server updated");
      closeServerModal();
      await loadServers();
      if (state.selectedServerId === id) await refreshWorkspace();
    }
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btn.textContent = id ? "Test & save" : "Test, save & provision";
  }
}

async function probeServer(id) {
  try {
    const resp = await api("/api/servers/" + id + "/probe", { method: "POST", body: {} });
    await refreshJobs();
    if (resp.job) {
      const done = await waitForJob(resp.job.id, 120000);
      await refreshJobs();
      if (done.status !== "success") throw new Error(done.error || "Probe failed");
    }
    showToast("Server refreshed");
    await loadServers();
    if (state.selectedServerId === id && state.view === "server") await refreshWorkspace();
  } catch (err) {
    showToast("Probe failed: " + err.message, "err");
    await loadServers();
  }
}

async function deleteServer(id) {
  const s = state.servers.find((x) => x.id === id);
  if (!confirm('Delete server "' + (s ? s.name : id) + '" from the dashboard? This does not touch the remote server.')) return;
  try {
    const resp = await api("/api/servers/" + id, { method: "DELETE" });
    await refreshJobs();
    if (resp.job) {
      const done = await waitForJob(resp.job.id, 60000);
      await refreshJobs();
      if (done.status !== "success") throw new Error(done.error || "Delete failed");
    }
    showToast("Server removed");
    if (state.selectedServerId === id) { state.selectedServerId = null; showView("servers"); }
    await loadServers();
  } catch (err) { showToast("Delete failed: " + err.message, "err"); }
}

export function initServers() {
  state.loadServers = loadServers;
  state.openServerModal = openServerModal;
  $("add-server-btn").addEventListener("click", () => openServerModal(null));
  $("sidebar-add-server").addEventListener("click", () => openServerModal(null));
  $("refresh-servers-btn").addEventListener("click", loadServers);
  $("server-form").addEventListener("submit", submitServerForm);
  $("sidebar-servers").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-server-id]");
    if (btn) openServer(Number(btn.getAttribute("data-server-id")), "dashboard");
  });
  $("servers-grid").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-action]");
    if (!btn) return;
    const action = btn.getAttribute("data-action");
    const id = Number(btn.getAttribute("data-id"));
    if (action === "open-server") openServer(id, "dashboard");
    else if (action === "manage-users") openServer(id, "users");
    else if (action === "probe-server") probeServer(id);
    else if (action === "edit-server") {
      const server = state.servers.find((s) => s.id === id);
      if (server) openServerModal(server);
    } else if (action === "delete-server") deleteServer(id);
  });
}
