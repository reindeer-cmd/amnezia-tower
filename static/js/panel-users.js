/* Unified panel users page: users, assignments, quotas, expiry and config jobs. */
import { api, esc, showToast, copyText, fmtDate, healthBadge } from "./api.js";
import { state, $ } from "./state.js";
import { refreshJobs, activeJobFor, waitForJob } from "./jobs.js";
import { showConfigModal } from "./users.js";

const SERVICE_LABELS = { awg: "AmneziaWG", xray: "Xray VLESS", telegram_mt: "Telegram MTProxy", telegram_web: "Telegram Web" };
const SERVICES = ["awg", "xray", "telegram_mt", "telegram_web"];
let editingUserId = null;
let configUserId = null;

function statusBadgeFor(user) {
  const status = user.status || "active";
  const map = {
    active: ["online", "Active"],
    working: ["warn", "Working"],
    disabled: ["offline", "Disabled"],
    expired: ["offline", "Expired"],
    data_limit: ["warn", "Data limit"],
    pending: ["warn", "Pending"],
  };
  const item = map[status] || ["warn", status];
  const title = user.blocked_reason ? ' title="' + esc(user.blocked_reason) + '"' : "";
  return '<span class="badge ' + item[0] + '"' + title + ">" + item[1] + "</span>";
}

function fmtGB(n) {
  const v = Number(n) || 0;
  if (!v) return "0";
  return v >= 100 ? v.toFixed(0) : v.toFixed(2).replace(/\.?0+$/, "");
}

function usageCell(u) {
  if (!u.data_limit_bytes) return '<span class="muted">' + fmtGB(u.used_gb) + " GB / ∞</span>";
  const pct = Math.min(100, Math.round((u.used_bytes / u.data_limit_bytes) * 1000) / 10);
  return '<div class="pu-usage"><span>' + fmtGB(u.used_gb) + " / " + fmtGB(u.data_limit_gb) + ' GB</span><div class="job-progress small"><div class="job-progress-fill" style="width:' + pct + '%"></div></div></div>';
}

function assignmentsSummary(u) {
  if (!u.assignments || !u.assignments.length) return '<span class="muted">No services</span>';
  return '<div class="pu-tags">' + u.assignments.map((a) =>
    '<span class="pu-tag' + (a.active ? " on" : "") + '" title="' + esc(a.server_name + " · " + a.label) + '">' +
    esc(a.server_name) + " · " + esc(SERVICE_LABELS[a.service] || a.service) +
    (a.active ? "" : " (" + esc(a.status || "off") + ")") + "</span>"
  ).join("") + "</div>";
}

function renderPanelUsers() {
  const wrap = $("panel-users-list");
  if (!wrap) return;
  const users = state.panelUsers || [];
  if (!users.length) {
    wrap.innerHTML = '<div class="empty">No panel users yet. Click <b>+ Add user</b> to create one with service assignments and limits.</div>';
    return;
  }
  wrap.innerHTML = '<div class="table-wrap"><table class="peers-table panel-users-table"><thead><tr>' +
    '<th>User</th><th>Status</th><th>Expires</th><th>Data usage</th><th>Speed</th><th>Services / protocols</th><th>Actions</th>' +
    "</tr></thead><tbody>" + users.map((u) => {
      const lock = activeJobFor("user", String(u.id));
      const job = lock || (u.active_job || null);
      const cfgJobs = (state.jobs || []).filter((j) => (j.status === "queued" || j.status === "running") &&
        j.target_type === "config" && String(j.target_key).endsWith(":" + u.id));
      const locked = !!job;
      const progress = job ? '<div class="pu-job" data-job-id="' + job.id + '"><span class="badge warn">' + esc(job.message || job.action || "Working") + "</span>" +
        '<div class="job-progress small"><div class="job-progress-fill" style="width:' + Math.max(0, Math.min(100, Number(job.progress) || 0)) + '%"></div></div></div>' : "";
      return "<tr" + (locked ? ' class="is-locked"' : "") + ">" +
        '<td><div class="peer-cell"><div class="peer-avatar">' + esc((u.name || "?").slice(0, 2).toUpperCase()) + '</div><div><div class="peer-name">' + esc(u.name) +
        (locked ? ' <span class="lock-pill">🔒 working</span>' : "") + '</div><div class="peer-ip">' + esc(u.note || "") + "</div></div></div></td>" +
        "<td>" + statusBadgeFor(u) + progress + "</td>" +
        '<td class="muted">' + (u.expires_at ? esc(fmtDate(u.expires_at)) : "Never") + "</td>" +
        "<td>" + usageCell(u) + "</td>" +
        '<td class="mono">' + (u.speed_limit_mbps ? esc(String(u.speed_limit_mbps)) + " Mbps" : "Unlimited") + "</td>" +
        "<td>" + assignmentsSummary(u) + "</td>" +
        '<td><div class="row-actions">' +
        '<button class="ghost-btn small" data-pu-action="configs" data-id="' + u.id + '"' + ((locked || cfgJobs.length) ? " disabled" : "") + ">Configs</button>" +
        '<button class="ghost-btn small" data-pu-action="edit" data-id="' + u.id + '"' + (locked ? " disabled" : "") + ">Edit</button>" +
        '<button class="ghost-btn small danger" data-pu-action="delete" data-id="' + u.id + '"' + (locked ? " disabled" : "") + ">Delete</button>" +
        "</div></td></tr>";
    }).join("") + "</tbody></table></div>";
}

export async function loadPanelUsers() {
  try {
    const data = await api("/api/users");
    state.panelUsers = data.users || [];
    renderPanelUsers();
  } catch (err) {
    const wrap = $("panel-users-list");
    if (wrap) wrap.innerHTML = '<div class="empty server-error">Failed to load users: ' + esc(err.message) + "</div>";
  }
}

function toLocalInput(ts) {
  if (!ts) return "";
  const d = new Date(Number(ts) * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes());
}

function renderAssignmentPicker(user) {
  const box = $("pu-assignments");
  if (!box) return;
  const servers = state.servers || [];
  if (!servers.length) {
    box.innerHTML = '<div class="hint">No servers yet. Add a server first.</div>';
    return;
  }
  const existing = new Map();
  (user && user.assignments || []).forEach((a) => existing.set(a.server_id + ":" + a.service, true));
  box.innerHTML = servers.map((s) => {
    const checks = SERVICES.map((svc) => {
      const id = "pu-assign-" + s.id + "-" + svc;
      const checked = existing.has(s.id + ":" + svc) ? " checked" : "";
      return '<label class="check-label" for="' + id + '"><input type="checkbox" id="' + id + '" data-assign-server="' + s.id + '" data-assign-service="' + svc + '"' + checked + "> " + esc(SERVICE_LABELS[svc]) + "</label>";
    }).join("");
    return '<div class="pu-assign-server"><div class="pu-assign-title">' + esc(s.name) + ' <span class="mono">' + esc(s.ssh_host) + "</span></div>" + checks + "</div>";
  }).join("");
}

function openPanelUserModal(user) {
  editingUserId = user ? user.id : null;
  $("panel-user-modal-title").textContent = user ? "Edit user — " + user.name : "Add user";
  $("pu-name").value = user ? (user.name || "") : "";
  $("pu-note").value = user ? (user.note || "") : "";
  $("pu-expires").value = user ? toLocalInput(user.expires_at) : "";
  $("pu-data-limit").value = user ? (user.data_limit_gb || 0) : 0;
  $("pu-speed-limit").value = user ? (user.speed_limit_mbps || 0) : 0;
  $("pu-enabled").checked = user ? !!user.enabled : true;
  $("panel-user-error").classList.add("hidden");
  $("panel-user-save-btn").disabled = false;
  $("panel-user-save-btn").textContent = "Save & sync user";
  renderAssignmentPicker(user);
  $("panel-user-modal").classList.remove("hidden");
  $("pu-name").focus();
}

function collectAssignments() {
  const map = new Map();
  document.querySelectorAll("#pu-assignments input[data-assign-service]:checked").forEach((el) => {
    const sid = Number(el.getAttribute("data-assign-server"));
    const svc = el.getAttribute("data-assign-service");
    if (!map.has(sid)) map.set(sid, []);
    map.get(sid).push(svc);
  });
  return Array.from(map.entries()).map(([server_id, services]) => ({ server_id, services }));
}

async function submitPanelUser(event) {
  event.preventDefault();
  const errEl = $("panel-user-error");
  errEl.classList.add("hidden");
  const btn = $("panel-user-save-btn");
  const expiresRaw = $("pu-expires").value;
  const body = {
    name: $("pu-name").value.trim(),
    note: $("pu-note").value.trim(),
    enabled: $("pu-enabled").checked,
    expires_at: expiresRaw ? Math.floor(new Date(expiresRaw).getTime() / 1000) : null,
    data_limit_gb: Number($("pu-data-limit").value) || 0,
    speed_limit_mbps: Number($("pu-speed-limit").value) || 0,
    assignments: collectAssignments(),
  };
  if (!body.name) { errEl.textContent = "User name is required"; errEl.classList.remove("hidden"); return; }
  btn.disabled = true;
  btn.textContent = "Starting sync job…";
  try {
    const path = editingUserId ? "/api/users/" + editingUserId : "/api/users";
    const resp = await api(path, { method: editingUserId ? "PATCH" : "POST", body });
    $("panel-user-modal").classList.add("hidden");
    showToast("User saved — syncing server accounts in background");
    await refreshJobs();
    if (state.selectedServerId && state.view === "server") { /* server workspace refreshes when needed */ }
    await loadPanelUsers();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btn.textContent = "Save & sync user";
  }
}

async function deletePanelUser(user) {
  if (!confirm('Delete user "' + user.name + '" and remove their server accounts?')) return;
  try {
    await api("/api/users/" + user.id, { method: "DELETE" });
    showToast("Deleting user and server accounts in background");
    await refreshJobs();
    await loadPanelUsers();
  } catch (err) { showToast("Delete failed: " + err.message, "err"); }
}

function openConfigPicker(user) {
  configUserId = user.id;
  $("panel-user-config-title").textContent = "Configs — " + user.name;
  $("panel-user-config-result").textContent = "";
  const list = $("panel-user-config-list");
  if (!user.assignments || !user.assignments.length) {
    list.innerHTML = '<div class="empty">This user has no service assignments. Edit the user and select services first.</div>';
  } else {
    list.innerHTML = user.assignments.map((a, idx) => {
      const key = a.server_id + ":" + a.service + ":" + user.id;
      const cfgJob = activeJobFor("config", key);
      const disabled = (!a.active || !!cfgJob) ? " disabled" : "";
      const status = cfgJob ? '<span class="badge warn">' + esc(cfgJob.message || "Working") + "</span>" :
        (!a.active ? '<span class="badge offline">' + esc(a.status || "inactive") + "</span>" : '<span class="badge online">Ready</span>');
      return '<div class="pu-config-row"><div><b>' + esc(a.server_name) + "</b> · " + esc(SERVICE_LABELS[a.service] || a.service) + " " + status + "</div>" +
        '<button class="primary-btn small" data-pu-config-idx="' + idx + '"' + disabled + ">Generate config</button></div>";
    }).join("");
  }
  $("panel-user-config-modal").classList.remove("hidden");
}

async function generateUserConfig(idx) {
  const user = (state.panelUsers || []).find((u) => u.id === configUserId);
  if (!user) return;
  const a = (user.assignments || [])[idx];
  if (!a) return;
  const result = $("panel-user-config-result");
  result.textContent = "Starting config job…";
  try {
    const resp = await api("/api/users/" + user.id + "/config", {
      method: "POST", body: { server_id: a.server_id, service: a.service },
    });
    const job = resp.job;
    result.textContent = "Generating config… (job #" + job.id + ")";
    await refreshJobs();
    const done = await waitForJob(job.id, 120000);
    await refreshJobs();
    if (done.status !== "success") throw new Error(done.error || "Config job failed");
    const res = done.result || {};
    if (res.type === "config" && res.config) {
      $("panel-user-config-modal").classList.add("hidden");
      showConfigModal(res.user || { name: user.name, clientId: res.config.uuid || "" }, res.config);
    } else if (res.type === "links") {
      const links = res.links || {};
      result.innerHTML = '<div class="service-links">' +
        (links.tg_link ? '<div class="link-row"><span>tg link</span><code>' + esc(links.tg_link) + '</code><button type="button" class="ghost-btn small" data-copy="' + esc(links.tg_link) + '">Copy</button></div>' : "") +
        (links.tme_link ? '<div class="link-row"><span>t.me link</span><code>' + esc(links.tme_link) + '</code><button type="button" class="ghost-btn small" data-copy="' + esc(links.tme_link) + '">Copy</button></div>' : "") +
        "</div>";
    } else {
      result.textContent = "Config ready.";
    }
  } catch (err) {
    result.textContent = err.message;
    showToast("Config failed: " + err.message, "err");
  }
}

export function initPanelUsers() {
  state.loadPanelUsers = loadPanelUsers;
  $("panel-users-refresh-btn").addEventListener("click", loadPanelUsers);
  $("add-panel-user-btn").addEventListener("click", () => openPanelUserModal(null));
  $("panel-user-form").addEventListener("submit", submitPanelUser);
  $("panel-users-list").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-pu-action]");
    if (!btn) return;
    const id = Number(btn.getAttribute("data-id"));
    const user = (state.panelUsers || []).find((u) => u.id === id);
    if (!user) return;
    const action = btn.getAttribute("data-pu-action");
    if (action === "edit") openPanelUserModal(user);
    else if (action === "delete") deletePanelUser(user);
    else if (action === "configs") openConfigPicker(user);
  });
  $("panel-user-config-list").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-pu-config-idx]");
    if (btn) generateUserConfig(Number(btn.getAttribute("data-pu-config-idx")));
  });
  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-copy]");
    if (btn) copyText(btn.getAttribute("data-copy"), "Link");
  });
  state.onJobsPoll = () => {
    if (state.view === "panel-users") renderPanelUsers();
  };
  loadPanelUsers();
}
