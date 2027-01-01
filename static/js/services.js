/* Per-server Services tab: status, config forms and actions for all services. */
import { api, esc, showToast, healthBadge, serviceIcon, copyText } from "./api.js";
import { state, $ } from "./state.js";
import { refreshJobs, activeJobFor, waitForJob } from "./jobs.js";

function actionBtn(service, action, label, cls) {
  return '<button type="button" class="' + (cls || "ghost-btn small") + '" data-svc-action="' + action +
    '" data-service="' + service + '">' + esc(label) + "</button>";
}

function serviceActions(svc) {
  const id = svc.id;
  const running = !!svc.running;
  const exists = !!svc.exists;
  let btns = "";
  if (id === "awg" || id === "xray") {
    btns += actionBtn(id, "install", exists ? "Repair / restart" : "Install", "primary-btn small");
    if (exists) {
      btns += actionBtn(id, running ? "stop" : "start", running ? "Stop" : "Start");
      btns += actionBtn(id, "restart", "Restart");
      btns += '<button type="button" class="ghost-btn small" data-svc-action="open-users" data-service="' + id + '">Users &amp; configs</button>';
    }
  } else if (id === "cloudflare") {
    btns += actionBtn(id, "apply", "Sync origin");
    btns += actionBtn(id, "deploy-cloudflare", "Sync &amp; Deploy Worker", "primary-btn small");
    btns += actionBtn(id, "test-cloudflare", "Test Worker");
    if (exists) {
      btns += actionBtn(id, running ? "stop" : "start", running ? "Stop origin" : "Start origin");
      btns += actionBtn(id, "restart", "Restart origin");
    }
  } else {
    btns += actionBtn(id, "install", exists ? "Reconfigure / reinstall" : "Install", "primary-btn small");
    if (exists) {
      btns += actionBtn(id, running ? "stop" : "start", running ? "Stop" : "Start");
      btns += actionBtn(id, "restart", "Restart");
      btns += actionBtn(id, "logs", "Logs");
    }
  }
  return btns;
}

function linksBox(links, kind) {
  if (!links) return "";
  const rows = [];
  if (links.tg_link) rows.push(['<div class="link-row"><span>tg link</span><code>' + esc(links.tg_link) + '</code><button type="button" class="ghost-btn small" data-copy="' + esc(links.tg_link) + '">Copy</button></div>']);
  if (links.tme_link) rows.push(['<div class="link-row"><span>t.me link</span><code>' + esc(links.tme_link) + '</code><button type="button" class="ghost-btn small" data-copy="' + esc(links.tme_link) + '">Copy</button></div>']);
  if (!rows.length) return '<div class="hint">Save settings to generate the link.</div>';
  return '<div class="service-links">' + rows.join("") + "</div>";
}

function cloudflareForm(svc) {
  const cf = svc.config || {};
  return '<form class="form-grid svc-form" data-svc-form="cloudflare" autocomplete="off">' +
    '<label class="check-label"><input type="checkbox" data-field="enabled" ' + (cf.enabled ? "checked" : "") + '> Use Cloudflare Worker for Xray configs</label>' +
    '<label>Cloudflare API token<input type="password" data-field="api_token" autocomplete="new-password" placeholder="' +
    (cf.has_token ? "Saved token …" + esc(cf.token_hint || "") + " (leave blank to keep)" : "Cloudflare API token") + '"></label>' +
    '<label>Account ID<input data-field="account_id" value="' + esc(cf.account_id || "") + '" placeholder="32-character account ID"></label>' +
    '<label>Worker name or ID<input data-field="worker_name" value="' + esc(cf.worker_name || "") + '" placeholder="my-vpn-worker"></label>' +
    '<label>Worker hostname<input data-field="worker_host" value="' + esc(cf.worker_host || "") + '" placeholder="name.subdomain.workers.dev"></label>' +
    '<label>Worker edge IP override (optional)<input data-field="worker_edge_ip" value="' + esc(cf.worker_edge_ip || "") + '" placeholder="e.g. 104.18.12.15"></label>' +
    '<label>WebSocket path<input data-field="ws_path" value="' + esc(cf.ws_path || "") + '" placeholder="/ws-..."></label>' +
    '<label>Origin port<input type="number" min="1" max="65535" data-field="origin_port" value="' + esc(cf.origin_port || 8080) + '"></label>' +
    '<label>Origin hostname (Worker → VPS)<input data-field="origin_host" value="' + esc(cf.origin_host || "") + '" placeholder="203-0-113-10.sslip.io"></label>' +
    '<div class="form-actions"><button type="submit" class="primary-btn small">Save Cloudflare settings</button></div>' +
    "</form>";
}

function dnsInfo(svc) {
  return '<div class="service-info"><span>Network</span><b class="mono">' + esc(svc.config.network || "amnezia-dns-net") +
    '</b><span>Internal IP</span><b class="mono">' + esc(svc.config.ip || "172.29.172.254") + "</b></div>";
}

function mtForm(svc) {
  const c = svc.config || {};
  const mode = c.transport_mode || "standard";
  const wm = c.workers_mode || "auto";
  return '<form class="form-grid svc-form" data-svc-form="telegram_mt" autocomplete="off">' +
    '<label>Port<input type="number" min="1" max="65535" data-field="port" value="' + esc(c.port || 8443) + '"></label>' +
    '<label>Transport<select data-field="transport_mode"><option value="standard"' + (mode === "standard" ? " selected" : "") + '>Standard MTProto</option><option value="faketls"' + (mode === "faketls" ? " selected" : "") + '>FakeTLS</option></select></label>' +
    '<label>FakeTLS domain<input data-field="tls_domain" value="' + esc(c.tls_domain || "googletagmanager.com") + '"></label>' +
    '<label>Public host (for links)<input data-field="public_host" value="' + esc(c.public_host || "") + '"></label>' +
    '<label>Promoted channel tag (optional, 32 hex)<input data-field="tag" value="' + esc(c.tag || "") + '"></label>' +
    '<label>Workers mode<select data-field="workers_mode"><option value="auto"' + (wm === "auto" ? " selected" : "") + '>Auto</option><option value="manual"' + (wm === "manual" ? " selected" : "") + '>Manual</option></select></label>' +
    '<label>Workers (manual)<input type="number" min="0" max="19" data-field="workers" value="' + esc(c.workers || "2") + '"></label>' +
    '<label>Secret (32 hex)<input data-field="secret" value="' + esc(c.secret || "") + '"></label>' +
    '<label class="check-label"><input type="checkbox" data-field="regenerate_secret"> Regenerate secret on save</label>' +
    '<div class="form-actions"><button type="submit" class="primary-btn small">Save MTProxy settings</button></div>' +
    "</form>" + linksBox(svc.links, "mt");
}

function webForm(svc) {
  const c = svc.config || {};
  const carriers = [["https", "HTTPS"], ["https-lanes", "HTTPS lanes"], ["websocket", "WebSocket"], ["websocket-lanes", "WebSocket lanes"]];
  return '<div class="hint">Telegram Web proxy (TProxy + Caddy) needs a domain pointing to this server; ports 80 and 443 must be reachable for ACME certificates. Classic MTProxy links will not work with it.</div>' +
    '<form class="form-grid svc-form" data-svc-form="telegram_web" autocomplete="off">' +
    '<label>Hostname (domain)<input data-field="hostname" value="' + esc(c.hostname || "") + '" placeholder="proxy.example.com"></label>' +
    '<label>ACME email<input data-field="acme_email" value="' + esc(c.acme_email || "") + '" placeholder="you@example.com"></label>' +
    '<label>Carrier mode<select data-field="carrier_mode">' + carriers.map(([v, l]) => '<option value="' + v + '"' + ((c.carrier_mode || "https") === v ? " selected" : "") + ">" + l + "</option>").join("") + "</select></label>" +
    '<label>HTTP port<input type="number" min="1" max="65535" data-field="http_port" value="' + esc(c.http_port || 80) + '"></label>' +
    '<label>HTTPS port<input type="number" min="1" max="65535" data-field="https_port" value="' + esc(c.https_port || 443) + '"></label>' +
    '<label>Workers<input type="number" min="1" max="32" data-field="workers" value="' + esc(c.workers || "1") + '"></label>' +
    '<label>Secret (32 hex)<input data-field="secret" value="' + esc(c.secret || "") + '"></label>' +
    '<label class="check-label"><input type="checkbox" data-field="regenerate_secret"> Regenerate secret on save</label>' +
    '<div class="form-actions"><button type="submit" class="primary-btn small">Save Telegram Web settings</button></div>' +
    "</form>" + linksBox(svc.links, "web");
}

function renderServiceCard(svc, lockedJob) {
  const id = svc.id;
  const lockHtml = lockedJob ? '<div class="service-lock"><span class="badge warn">Working · ' + esc(lockedJob.message || lockedJob.action) + '</span>' +
    '<div class="job-progress small"><div class="job-progress-fill" style="width:' + Math.max(0, Math.min(100, Number(lockedJob.progress) || 0)) + '%"></div></div></div>' : "";
  let extra = "";
  if (id === "cloudflare") extra = cloudflareForm(svc);
  else if (id === "dns") extra = dnsInfo(svc);
  else if (id === "telegram_mt") extra = mtForm(svc);
  else if (id === "telegram_web") extra = webForm(svc);
  else if (id === "awg") {
    const d = state.detail || {};
    extra = '<div class="service-info"><span>Port</span><b class="mono">' + esc(d.listen_port || "—") +
      '</b><span>Endpoint</span><b class="mono">' + esc((d.server && (d.server.client_endpoint_host || d.server.ssh_host)) || "—") +
      ":" + esc((d.server && (d.server.client_endpoint_port || d.listen_port)) || "—") + "</b></div>";
  } else if (id === "xray") {
    const d = state.detail || {};
    const x = d.xray || {};
    extra = '<div class="service-info"><span>Port</span><b class="mono">' + esc(x.port || "—") +
      '</b><span>SNI</span><b class="mono">' + esc(x.sni || "—") + '</b><span>Security</span><b class="mono">' + esc(x.security || "—") + "</b></div>";
  }
  return '<article class="card service-card' + (lockedJob ? " is-locked" : "") + '" data-service-card="' + id + '">' +
    lockHtml +
    '<header class="service-head"><div class="service-icon">' + esc(serviceIcon(id)) + "</div>" +
    '<div class="service-title"><h3>' + esc(svc.label || id) + "</h3><p>" + esc(svc.description || "") + "</p></div>" +
    healthBadge(svc) + "</header>" +
    '<div class="service-meta"><span>Container</span><b class="mono">' + esc(svc.container || "—") + "</b>" +
    (svc.ports ? '<span>Ports</span><b class="mono">' + esc(svc.ports) + "</b>" : "") +
    '<span>Status</span><b class="mono">' + esc(svc.status || "—") + "</b></div>" +
    extra +
    '<div class="service-actions">' + serviceActions(svc) + "</div>" +
    '<pre class="service-log hidden" data-svc-log></pre>' +
    '<div class="hint service-result" data-svc-result></div>' +
    "</article>";
}

export function renderServices() {
  const wrap = $("ws-panel-services");
  const data = state.services;
  if (!wrap) return;
  if (!data || !data.services) {
    wrap.innerHTML = '<div class="card empty-card">Loading services…</div>';
    return;
  }
  const order = data.order || Object.keys(data.services);
  if (!state.selectedService || !order.includes(state.selectedService)) {
    state.selectedService = order[0] || null;
  }
  const sid = state.selectedServerId;
  const serverJob = activeJobFor("server", String(sid));
  const tabs = order.map((id) => {
    const svc = data.services[id];
    const job = serverJob || activeJobFor("service", sid + ":" + id);
    const active = id === state.selectedService;
    const pct = job ? Math.max(0, Math.min(100, Number(job.progress) || 0)) : 0;
    return '<button type="button" role="tab" class="service-tab' + (active ? " is-active" : "") +
      (job ? " is-locked" : "") + '" data-svc-tab="' + esc(id) + '">' +
      '<span class="service-icon small">' + esc(serviceIcon(id)) + "</span>" +
      '<span class="service-tab-text"><b>' + esc(svc.label || id) + "</b><small>" + esc(svc.container || "") + "</small></span>" +
      (job
        ? '<span class="service-tab-job"><span class="badge warn">' + esc(String(pct)) + '%</span></span>'
        : healthBadge(svc)) +
      "</button>";
  }).join("");
  const selected = data.services[state.selectedService];
  const selectedJob = selected ? (serverJob || activeJobFor("service", sid + ":" + state.selectedService)) : null;
  wrap.innerHTML =
    '<div class="ws-section-head"><div><h3>Services</h3><p>Select a service to configure or control it</p></div>' +
    (data.docker ? '<span class="badge online">Docker ' + esc(data.docker_version || "installed") + "</span>" : '<span class="badge warn">Docker missing</span>') +
    "</div>" +
    '<div class="service-tabs" role="tablist">' + tabs + "</div>" +
    '<div class="service-detail">' + (selected ? renderServiceCard(selected, selectedJob) : '<div class="card empty-card">No service selected</div>') + "</div>";
  wrap.querySelectorAll(".service-card.is-locked").forEach((card) => {
    card.querySelectorAll("button, input, select, textarea").forEach((el) => { el.disabled = true; });
  });
}

function collectServiceForm(form) {
  const service = form.getAttribute("data-svc-form");
  const body = {};
  form.querySelectorAll("[data-field]").forEach((el) => {
    const key = el.getAttribute("data-field");
    if (el.type === "checkbox") body[key] = el.checked;
    else if (el.type === "number") body[key] = el.value === "" ? null : Number(el.value);
    else body[key] = el.value;
  });
  if (service === "cloudflare") {
    // token blank means keep existing; backend ignores empty api_token
    if (!body.api_token) delete body.api_token;
    body.origin_port = body.origin_port || 8080;
  }
  return { service, body };
}

async function saveForm(form) {
  const sid = state.selectedServerId;
  const { service, body } = collectServiceForm(form);
  const result = form.querySelector("[data-svc-result]");
  try {
    const resp = await api("/api/servers/" + sid + "/services/" + service, { method: "PATCH", body });
    state.services = resp.services;
    renderServices();
    showToast("Settings saved");
    if (service === "cloudflare" && state.refreshWorkspace) state.refreshWorkspace();
  } catch (err) {
    showToast("Save failed: " + err.message, "err");
  }
}

async function runAction(btn) {
  const sid = state.selectedServerId;
  const service = btn.getAttribute("data-service");
  const action = btn.getAttribute("data-svc-action");
  if (action === "open-users") {
    state.protocol = service === "xray" ? "xray" : "awg";
    if (state.switchWsTab) state.switchWsTab("users");
    return;
  }
  let path = "/api/servers/" + sid + "/services/" + service + "/" + action;
  if (action === "deploy-cloudflare") path = "/api/servers/" + sid + "/services/cloudflare/deploy";
  else if (action === "test-cloudflare") path = "/api/servers/" + sid + "/services/cloudflare/test";
  const card = btn.closest("[data-service-card]");
  const result = card && card.querySelector("[data-svc-result]");
  const label = btn.textContent;
  btn.disabled = true;
  if (result) result.textContent = "Starting background job…";
  try {
    const resp = await api(path, { method: "POST", body: {} });
    if (resp.job) {
      if (result) result.textContent = "Job #" + resp.job.id + " started — progress shown in the Jobs tray.";
      await refreshJobs();
      renderServices();
      if (action === "logs") {
        const done = await waitForJob(resp.job.id, 120000);
        await refreshJobs();
        renderServices();
        const newCard = document.querySelector('[data-service-card="' + service + '"]');
        const log = newCard && newCard.querySelector("[data-svc-log]");
        if (done.status === "success" && log) {
          log.textContent = (done.result && done.result.logs) || "(no logs)";
          log.classList.remove("hidden");
        } else if (done.status !== "success") {
          showToast("Logs job failed: " + (done.error || ""), "err");
        }
      }
    } else {
      if (resp.services) state.services = resp.services;
      renderServices();
      showToast("Done");
      if (state.refreshWorkspace) await state.refreshWorkspace();
    }
  } catch (err) {
    if (result) result.textContent = err.message;
    showToast("Action failed: " + err.message, "err");
    btn.disabled = false;
    btn.textContent = label;
  }
}

export function initServices() {
  const panel = $("ws-panel-services");
  if (!panel) return;
  panel.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-svc-form]");
    if (!form) return;
    event.preventDefault();
    saveForm(form);
  });
  panel.addEventListener("click", (event) => {
    const tab = event.target.closest("[data-svc-tab]");
    if (tab) {
      state.selectedService = tab.getAttribute("data-svc-tab");
      renderServices();
      return;
    }
    const copyBtn = event.target.closest("[data-copy]");
    if (copyBtn) { copyText(copyBtn.getAttribute("data-copy"), "Link"); return; }
    const btn = event.target.closest("[data-svc-action]");
    if (btn) runAction(btn);
  });
}
