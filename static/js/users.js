/* Per-server Users & Configs tab: AmneziaWG + Xray users, config modal, QR/download. */
import { api, esc, showToast, shortKey, statusBadge, copyText, safeFileName, downloadText } from "./api.js";
import { state, $ } from "./state.js";
import { refreshJobs, waitForJob, activeJobFor } from "./jobs.js";

function isXrayProtocol() { return state.protocol === "xray"; }

function currentUsers() {
  const d = state.detail || {};
  if (isXrayProtocol()) return (d.xray && d.xray.users) || [];
  return d.users || [];
}

function renderServerSummary() {
  const d = state.detail;
  if (!d) return;
  const srv = d.server || {};
  const x = d.xray || {};
  const cfSvc = (state.services && state.services.services && state.services.services.cloudflare) || {};
  const cf = cfSvc.config || {};
  const cfOn = !!(cf.enabled && cf.config_ready);
  const endpointHost = srv.client_endpoint_host || srv.ssh_host;
  const endpointPort = srv.client_endpoint_port || d.listen_port || srv.detected_port || "—";
  const xHost = cfOn ? cf.worker_host : (x.endpoint_host || srv.xray_client_endpoint_host || srv.ssh_host);
  const xPort = cfOn ? 443 : (x.endpoint_port || x.port || srv.xray_client_endpoint_port || "—");
  const iface = d.interface_public || {};
  const params = ["Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4", "RandomTrailers", "DisableCookies", "RekeyAfterTime", "KeepaliveTimeout"]
    .filter((k) => iface[k] !== undefined && iface[k] !== "").map((k) => esc(k) + "=" + esc(iface[k])).join(" · ");
  $("server-summary").innerHTML =
    '<div class="summary-head"><div><h3>' + esc(srv.name || "Server") + '</h3>' +
    '<div class="server-host mono">' + esc(srv.ssh_user) + "@" + esc(srv.ssh_host) + ":" + esc(srv.ssh_port) + '</div></div>' +
    '<div class="summary-head-actions"><span class="proto-badge"><span class="proto-label">AWG</span>' +
    statusBadge(d.status, d.error, "AWG not installed") + '</span>' +
    '<span class="proto-badge"><span class="proto-label">Xray</span>' +
    statusBadge(x.status || "unknown", x.error, "Xray not installed") + "</span></div></div>" +
    (d.error ? '<div class="server-error">' + esc(d.error) + "</div>" : "") +
    (x.error && x.container_exists ? '<div class="server-error">Xray: ' + esc(x.error) + "</div>" : "") +
    '<div class="summary-grid">' +
    '<div><span class="k">AWG container</span><b class="mono">' + esc(d.container || "—") + "</b></div>" +
    '<div><span class="k">AWG port</span><b class="mono">' + esc(d.listen_port || "—") + "</b></div>" +
    '<div><span class="k">AWG endpoint</span><b class="mono">' + esc(endpointHost) + ":" + esc(endpointPort) + "</b></div>" +
    '<div><span class="k">AWG public key</span><b class="mono key-break">' + esc(d.server_public_key || "—") + "</b></div>" +
    '<div><span class="k">AWG subnet</span><b class="mono">' + esc(d.subnet_address || "—") + (d.subnet_cidr ? "/" + esc(d.subnet_cidr) : "") + "</b></div>" +
    '<div><span class="k">Xray container</span><b class="mono">' + esc(x.container || srv.xray_container || "amnezia-xray") + "</b></div>" +
    '<div><span class="k">Xray port</span><b class="mono">' + esc(cfOn ? "via Cloudflare Worker" : (x.port || "—")) + "</b></div>" +
    '<div><span class="k">Xray endpoint</span><b class="mono key-break">' + esc(xHost) + ":" + esc(xPort) + "</b></div>" +
    '<div><span class="k">Xray connection</span><b class="mono">' + (cfOn ? "WS · TLS · Cloudflare Worker" : esc(x.flow || "—") + " · " + esc(x.security || "—")) + "</b></div>" +
    '<div><span class="k">Xray public key</span><b class="mono key-break">' + esc(x.server_public_key || "—") + "</b></div>" +
    '<div><span class="k">Xray SNI / short ID</span><b class="mono key-break">' + esc(x.sni || "—") + " · " + esc(x.short_id || "—") + "</b></div>" +
    '<div><span class="k">Client DNS</span><b class="mono">' + esc(srv.client_dns || "—") + "</b></div>" +
    "</div>" +
    (params ? '<div class="summary-params">' + params + "</div>" : "");
}

function renderUsersTable() {
  const d = state.detail;
  if (!d) return;
  const isXray = isXrayProtocol();
  const x = d.xray || {};
  const awgUsers = d.users || [];
  const xrayUsers = x.users || [];
  $("awg-count").textContent = String(awgUsers.length);
  $("xray-count").textContent = String(xrayUsers.length);
  document.querySelectorAll("#protocol-switch .protocol-btn").forEach((b) => {
    b.classList.toggle("is-active", b.getAttribute("data-protocol") === state.protocol);
  });
  const sidNow = state.selectedServerId;
  const svcJob = activeJobFor("service", sidNow + ":" + state.protocol) || activeJobFor("server", String(sidNow));
  if (isXray) {
    $("manage-users-title").textContent = "Xray users";
    $("manage-user-count").textContent = xrayUsers.length + " user" + (xrayUsers.length === 1 ? "" : "s") +
      (x.container_exists ? " · " + (x.ok ? "server healthy" : (x.error || x.status || "not ready")) : " · Xray not installed");
    $("th-user-col2").textContent = "UUID";
    $("th-user-col3").textContent = "Flow";
    $("new-user-name").placeholder = "New Xray user";
    $("create-user-btn").textContent = "+ Create Xray user";
  } else {
    $("manage-users-title").textContent = "AmneziaWG users";
    $("manage-user-count").textContent = awgUsers.length + " user" + (awgUsers.length === 1 ? "" : "s") +
      (d.container_exists ? " · " + (d.status === "ok" ? "server healthy" : d.status) : " · not installed");
    $("th-user-col2").textContent = "Client IP";
    $("th-user-col3").textContent = "Public key";
    $("new-user-name").placeholder = "New AmneziaWG user";
    $("create-user-btn").textContent = "+ Create AWG user";
  }
  const available = isXray ? !!(x.container_exists && x.ok) : !!d.container_exists;
  $("new-user-name").disabled = !available || !!svcJob;
  $("create-user-btn").disabled = !available || !!svcJob;
  if (svcJob) {
    $("manage-user-count").innerHTML += ' · <span class="badge warn">Working: ' + esc(svcJob.message || svcJob.action) + "</span>";
  }
  const users = isXray ? xrayUsers : awgUsers;
  const body = $("manage-users-body");
  if (isXray && !x.container_exists) {
    body.innerHTML = '<tr><td colspan="6" class="empty">Xray container "' + esc(x.container || "amnezia-xray") + '" not installed on this server. Use Services → Xray core → Install.</td></tr>';
    return;
  }
  if (!users.length) {
    body.innerHTML = '<tr><td colspan="6" class="empty">No users yet. Create one above.</td></tr>';
    return;
  }
  if (isXray) {
    body.innerHTML = users.map((u, idx) => {
      const name = u.name || "(unnamed)";
      const cfgLock = activeJobFor("config", sidNow + ":" + state.protocol + ":" + u.clientId);
      const dis = (svcJob || cfgLock) ? " disabled" : "";
      return "<tr" + ((svcJob || cfgLock) ? ' class="is-locked"' : "") + ">" +
        '<td><div class="peer-cell"><div class="peer-avatar">' + esc(name.slice(0, 2).toUpperCase()) + '</div><div><div class="peer-name">' + esc(name) + "</div><div class=\"peer-ip\">" + (u.creationDate ? esc(u.creationDate) : "") + "</div></div></div></td>" +
        '<td class="mono" title="' + esc(u.clientId) + '">' + esc(shortKey(u.clientId)) + "</td>" +
        '<td class="mono">' + esc(u.flow || "—") + "</td>" +
        '<td class="muted">' + esc(u.creationDate || "—") + "</td>" +
        '<td><span class="badge online">Ready</span></td>' +
        '<td><div class="row-actions">' +
        '<button class="ghost-btn small" data-user-action="config" data-idx="' + idx + '"' + dis + '>Config / QR</button>' +
        '<button class="ghost-btn small" data-user-action="rename" data-idx="' + idx + '"' + dis + '>Rename</button>' +
        '<button class="ghost-btn small" data-user-action="reset" data-idx="' + idx + '" title="Generate a new UUID"' + dis + '>Reset UUID</button>' +
        '<button class="ghost-btn small danger" data-user-action="delete" data-idx="' + idx + '"' + dis + '>Delete</button>' +
        "</div></td></tr>";
    }).join("");
    return;
  }
  body.innerHTML = users.map((u, idx) => {
    const name = u.name || "(unnamed)";
    const has = !!u.has_config;
    const cfgLock = activeJobFor("config", sidNow + ":" + state.protocol + ":" + u.clientId);
    const dis = (svcJob || cfgLock) ? " disabled" : "";
    return "<tr" + ((svcJob || cfgLock) ? ' class="is-locked"' : "") + ">" +
      '<td><div class="peer-cell"><div class="peer-avatar">' + esc(name.slice(0, 2).toUpperCase()) + '</div><div><div class="peer-name">' + esc(name) + "</div><div class=\"peer-ip\">" + (u.creationDate ? esc(u.creationDate) : "") + "</div></div></div></td>" +
      '<td class="mono">' + esc(u.allowed_ip || "—") + "</td>" +
      '<td class="mono" title="' + esc(u.clientId) + '">' + esc(shortKey(u.clientId)) + "</td>" +
      '<td class="muted">' + esc(u.creationDate || "—") + "</td>" +
      '<td>' + (has ? '<span class="badge online">Stored</span>' : '<span class="badge offline">No key</span>') + "</td>" +
      '<td><div class="row-actions">' +
      (has
        ? '<button class="ghost-btn small" data-user-action="config" data-idx="' + idx + '"' + dis + '>Config / QR</button>'
        : '<button class="ghost-btn small" data-user-action="reset" data-idx="' + idx + '" title="Generate new keys for this user"' + dis + '>Create config</button>') +
      '<button class="ghost-btn small" data-user-action="rename" data-idx="' + idx + '"' + dis + '>Rename</button>' +
      '<button class="ghost-btn small danger" data-user-action="delete" data-idx="' + idx + '"' + dis + '>Delete</button>' +
      "</div></td></tr>";
  }).join("");
}

export function renderUsers(detail) {
  if (detail) state.detail = detail;
  if (!state.detail) return;
  renderServerSummary();
  renderUsersTable();
}

async function refreshAfterChange() {
  if (state.refreshWorkspace) await state.refreshWorkspace();
}

async function createUser(event) {
  event.preventDefault();
  const input = $("new-user-name");
  const name = input.value.trim();
  if (!name || !state.selectedServerId) return;
  const protocol = state.protocol;
  try {
    const resp = await api("/api/servers/" + state.selectedServerId + "/users", {
      method: "POST", body: { name, protocol },
    });
    const job = resp.job;
    if (!job) throw new Error("No background job returned");
    input.value = "";
    showToast((protocol === "xray" ? "Xray" : "AmneziaWG") + " user creation started");
    await refreshJobs();
    if (state.detail) renderUsers(state.detail);
    const done = await waitForJob(job.id, 180000);
    await refreshJobs();
    if (done.status !== "success") throw new Error(done.error || "Job failed");
    const result = done.result || {};
    showToast((protocol === "xray" ? "Xray" : "AmneziaWG") + " user created");
    if (result.user && result.config) showConfigModal(result.user, result.config);
    await refreshAfterChange();
  } catch (err) {
    showToast("Create user failed: " + err.message, "err");
  }
}

async function runUserJob(path, body, successToast) {
  const resp = await api(path, { method: "POST", body });
  const job = resp.job;
  if (!job) throw new Error("No background job returned");
  await refreshJobs();
  if (state.detail) renderUsers(state.detail);
  const done = await waitForJob(job.id, 180000);
  await refreshJobs();
  if (done.status !== "success") throw new Error(done.error || "Job failed");
  if (successToast) showToast(successToast);
  return done.result || {};
}

async function handleUserAction(btn) {
  const action = btn.getAttribute("data-user-action");
  const idx = Number(btn.getAttribute("data-idx"));
  const protocol = state.protocol;
  const users = currentUsers();
  const user = users[idx];
  if (!user) return;
  const serverId = state.selectedServerId;
  const baseBody = { client_id: user.clientId, protocol };
  if (action === "config") {
    try {
      const resp = await api("/api/servers/" + serverId + "/users/config", { method: "POST", body: baseBody });
      await refreshJobs();
      if (state.detail) renderUsers(state.detail);
      const done = await waitForJob(resp.job.id, 120000);
      await refreshJobs();
      if (done.status !== "success") throw new Error(done.error || "Config job failed");
      const result = done.result || {};
      showConfigModal(result.user, result.config);
    } catch (err) { showToast("Config failed: " + err.message, "err"); }
  } else if (action === "reset") {
    const label = user.name || user.allowed_ip || user.clientId;
    const msg = protocol === "xray"
      ? 'Generate a new UUID for "' + label + '"? The old config stops working.'
      : 'Generate new keys for "' + label + '"? The old device config stops working.';
    if (!confirm(msg)) return;
    try {
      const result = await runUserJob("/api/servers/" + serverId + "/users/reset", baseBody,
        protocol === "xray" ? "New UUID generated" : "New keys generated");
      if (result.user && result.config) showConfigModal(result.user, result.config);
      await refreshAfterChange();
    } catch (err) { showToast("Reset failed: " + err.message, "err"); }
  } else if (action === "rename") {
    const newName = prompt("New name for " + (user.name || user.allowed_ip || user.clientId), user.name || "");
    if (!newName || !newName.trim()) return;
    try {
      await runUserJob("/api/servers/" + serverId + "/users/rename",
        { client_id: user.clientId, protocol, name: newName.trim() }, "User renamed");
      await refreshAfterChange();
    } catch (err) { showToast("Rename failed: " + err.message, "err"); }
  } else if (action === "delete") {
    if (!confirm('Delete user "' + (user.name || user.allowed_ip || user.clientId) + '" from the server?')) return;
    try {
      await runUserJob("/api/servers/" + serverId + "/users/delete", baseBody, "User deleted");
      await refreshAfterChange();
    } catch (err) { showToast("Delete failed: " + err.message, "err"); }
  }
}

export function showConfigModal(user, config) {
  const isXray = (config.protocol === "xray") || state.protocol === "xray";
  state.currentConfig = { user, config, isXray };
  $("config-title").textContent = "Config — " + (user.name || user.allowed_ip || user.clientId || "");
  const qr = $("config-qr");
  const qrList = (config.qr_svgs && config.qr_svgs.length) ? config.qr_svgs : (config.qr_svg ? [config.qr_svg] : []);
  if (qrList.length) {
    qr.innerHTML = qrList.map((svg, i) =>
      '<div class="qr-item"><img alt="Amnezia config QR ' + (i + 1) + '" src="' + svg + '">' +
      (qrList.length > 1 ? '<span class="qr-label">QR ' + (i + 1) + " / " + qrList.length + "</span>" : "") +
      "</div>"
    ).join("");
    $("config-qr-hint").textContent = qrList.length > 1
      ? "Scan all " + qrList.length + " QR codes in order with the Amnezia app"
      : "Scan this QR with the Amnezia app";
  } else {
    qr.innerHTML = '<div class="empty">QR unavailable. Use the vpn:// key below.</div>';
    $("config-qr-hint").textContent = "";
  }
  const vlessWrap = $("config-vless-qr-wrap");
  const vlessSection = $("config-vless-section");
  if (isXray) {
    vlessWrap.classList.remove("hidden");
    vlessSection.classList.remove("hidden");
    $("config-vless-qr").innerHTML = config.vless_qr_svg
      ? '<div class="qr-item"><img alt="VLESS link QR" src="' + config.vless_qr_svg + '"></div>'
      : '<div class="empty">VLESS QR unavailable. Copy the vless:// link below.</div>';
    $("config-vless-url").value = config.vless_url || "";
    $("config-native-label").textContent = "Native Xray client config (JSON)";
    $("copy-native-btn").textContent = "Copy Xray JSON";
    $("download-native-btn").textContent = "Download xray.json";
    $("config-vpn-label").textContent = "Amnezia vpn:// key (for Amnezia app)";
    $("config-vless-label").textContent = "Native Xray share link (vless://)";
    const viaCf = config.via === "cloudflare" || config.cloudflare === true;
    $("config-meta").innerHTML =
      '<div class="meta-row"><span>UUID</span><b class="mono key-break">' + esc(config.uuid || user.clientId || "") + "</b></div>" +
      '<div class="meta-row"><span>Endpoint</span><b class="mono">' + esc(config.endpoint_host) + ":" + esc(config.endpoint_port) + "</b></div>" +
      '<div class="meta-row"><span>Protocol</span><b class="mono">' + (viaCf ? "VLESS · WS · TLS · via Cloudflare Worker" : "VLESS · " + esc(config.security || "reality") + " · " + esc(config.flow || "no flow")) + "</b></div>" +
      '<div class="meta-row"><span>SNI</span><b class="mono">' + esc(config.sni || "—") + "</b></div>" +
      '<div class="meta-row"><span>Fingerprint</span><b class="mono">' + esc(config.fingerprint || "firefox") + "</b></div>" +
      (viaCf
        ? '<div class="meta-row"><span>Connect IP</span><b class="mono">' + esc(config.connect_host || config.endpoint_host) + "</b></div>" +
          '<div class="meta-row"><span>WebSocket path</span><b class="mono key-break">' + esc(config.ws_path || "—") + "</b></div>"
        : '<div class="meta-row"><span>Server public key</span><b class="mono key-break">' + esc(config.server_public_key || "—") + "</b></div>" +
          '<div class="meta-row"><span>Short ID</span><b class="mono key-break">' + esc(config.short_id || "—") + "</b></div>") +
      '<div class="meta-row"><span>DNS</span><b class="mono">' + esc(config.dns || "—") + "</b></div>";
  } else {
    vlessWrap.classList.add("hidden");
    vlessSection.classList.add("hidden");
    $("config-vless-url").value = "";
    $("config-native-label").textContent = "AmneziaWG native config";
    $("copy-native-btn").textContent = "Copy config";
    $("download-native-btn").textContent = "Download .conf";
    $("config-vpn-label").textContent = "Amnezia vpn:// key (QR payload)";
    $("config-meta").innerHTML =
      '<div class="meta-row"><span>Client IP</span><b class="mono">' + esc(config.client_ip) + "</b></div>" +
      '<div class="meta-row"><span>Endpoint</span><b class="mono">' + esc(config.endpoint_host) + ":" + esc(config.endpoint_port) + "</b></div>" +
      '<div class="meta-row"><span>DNS</span><b class="mono">' + esc(config.dns) + "</b></div>" +
      '<div class="meta-row"><span>Server key</span><b class="mono key-break">' + esc(config.server_public_key) + "</b></div>";
  }
  $("config-native").value = config.native_config || "";
  $("config-vpn-url").value = config.vpn_url || "";
  $("config-modal").classList.remove("hidden");
}

function closeModal(id) { $(id).classList.add("hidden"); }

function downloadNative() {
  if (!state.currentConfig) return;
  const { user, config, isXray } = state.currentConfig;
  const base = safeFileName(user.name || user.allowed_ip || user.clientId);
  if (isXray) downloadText(base + "-xray.json", config.native_config || "", "application/json");
  else downloadText(base + "-amneziawg.conf", config.native_config || "", "text/plain");
}
function downloadVpnKey() {
  if (!state.currentConfig) return;
  const { user, config, isXray } = state.currentConfig;
  const base = safeFileName(user.name || user.allowed_ip || user.clientId);
  downloadText(base + (isXray ? "-amnezia-xray.vpn" : "-amnezia-awg.vpn"), config.vpn_url || "", "text/plain");
}
function downloadVless() {
  if (!state.currentConfig) return;
  const { user, config } = state.currentConfig;
  const base = safeFileName(user.name || user.allowed_ip || user.clientId);
  downloadText(base + "-vless.txt", config.vless_url || "", "text/plain");
}

export function initUsers() {
  document.querySelectorAll("#protocol-switch .protocol-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.protocol = btn.getAttribute("data-protocol") || "awg";
      renderUsers();
    });
  });
  $("create-user-form").addEventListener("submit", createUser);
  $("manage-users-body").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-user-action]");
    if (btn) handleUserAction(btn);
  });
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.getAttribute("data-close")));
  });
  document.querySelectorAll(".modal").forEach((modal) => {
    modal.addEventListener("click", (event) => { if (event.target === modal) modal.classList.add("hidden"); });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") document.querySelectorAll(".modal").forEach((m) => m.classList.add("hidden"));
  });
  $("copy-native-btn").addEventListener("click", () => {
    if (state.currentConfig) copyText(state.currentConfig.config.native_config || "", "Config");
  });
  $("copy-vpn-btn").addEventListener("click", () => {
    if (state.currentConfig) copyText(state.currentConfig.config.vpn_url || "", "vpn:// key");
  });
  $("download-native-btn").addEventListener("click", downloadNative);
  $("download-vpn-btn").addEventListener("click", downloadVpnKey);
  $("copy-vless-btn").addEventListener("click", () => {
    if (state.currentConfig) copyText(state.currentConfig.config.vless_url || "", "VLESS link");
  });
  $("download-vless-btn").addEventListener("click", downloadVless);
}
