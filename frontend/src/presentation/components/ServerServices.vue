<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useWorkspaceStore } from "../../application/stores/workspace";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import { copyText } from "../../infrastructure/api";
import { SERVICE_ICONS } from "../../domain/constants";
import AppIcon from "./AppIcon.vue";

const ws = useWorkspaceStore();
const router = useRouter();
const jobs = useJobsStore();
const ui = useUiStore();

const error = ref("");
const resultText = ref("");
const busyAction = ref("");
const saving = ref(false);
const logsOpen = ref(false);
let logTimer = 0;

const services = computed(() => ws.services?.services || {});
const order = computed<string[]>(() => ws.services?.order || []);
const selected = computed(() => ws.selectedService || order.value[0] || "awg");
const svc = computed<any>(() => services.value[selected.value] || {});
const serverId = computed(() => ws.serverId);
const serverLock = computed(() => (serverId.value ? jobs.activeJobFor("server", serverId.value) : null));
const serviceLock = computed(() => (serverId.value ? jobs.activeJobFor("service", `${serverId.value}:${selected.value}`) : null));
const lock = computed(() => serverLock.value || serviceLock.value);
const logsState = computed(() => ws.logsByService[selected.value] || null);

const cf = reactive({
  enabled: false,
  api_token: "",
  account_id: "",
  worker_name: "",
  worker_host: "",
  worker_edge_ip: "",
  ws_path: "",
  origin_port: 8080,
  origin_host: "",
});
const mt = reactive({
  port: 8443,
  transport_mode: "standard",
  tls_domain: "googletagmanager.com",
  public_host: "",
  tag: "",
  workers_mode: "auto",
  workers: "2",
  secret: "",
  regenerate_secret: false,
});
const web = reactive({
  hostname: "",
  acme_email: "",
  carrier_mode: "https",
  http_port: 80,
  https_port: 443,
  workers: "1",
  secret: "",
  regenerate_secret: false,
});
const xr = reactive({
  release: "v26.10.31",
  // Values mirror the Amnezia client Xray server config defaults.

  port: 443,
  transport: "raw",
  security: "reality",
  flow: "xtls-rprx-vision",
  sni: "dl.google.com",
  fingerprint: "firefox",
  alpn: "h2",
  xhttp_mode: "stream-one",
  xhttp_host: "www.googletagmanager.com",
  xhttp_path: "/",
  xhttp_uplink_method: "POST",
  xhttp_disable_grpc: true,
  xhttp_disable_sse: true,
  mkcp_tti: "50",
  mkcp_mtu: "1350",
  mkcp_uplink_capacity: "5",
  mkcp_downlink_capacity: "20",
  mkcp_cwnd_multiplier: "1",
  mkcp_max_sending_window: "",
});
const xrayFingerprints = ["chrome", "firefox", "safari", "ios", "android", "edge", "360", "qq", "random"];

function resetForms() {
  const c = services.value.cloudflare?.config || {};
  cf.enabled = !!c.enabled;
  cf.api_token = "";
  cf.account_id = c.account_id || "";
  cf.worker_name = c.worker_name || "";
  cf.worker_host = c.worker_host || "";
  cf.worker_edge_ip = c.worker_edge_ip || "";
  cf.ws_path = c.ws_path || "";
  cf.origin_port = Number(c.origin_port || 8080);
  cf.origin_host = c.origin_host || "";
  const m = services.value.telegram_mt?.config || {};
  mt.port = Number(m.port || 8443);
  mt.transport_mode = m.transport_mode || "standard";
  mt.tls_domain = m.tls_domain || "googletagmanager.com";
  mt.public_host = m.public_host || "";
  mt.tag = m.tag || "";
  mt.workers_mode = m.workers_mode || "auto";
  mt.workers = String(m.workers ?? "2");
  mt.secret = m.secret || "";
  mt.regenerate_secret = false;
  const w = services.value.telegram_web?.config || {};
  web.hostname = w.hostname || "";
  web.acme_email = w.acme_email || "";
  web.carrier_mode = w.carrier_mode || "https";
  web.http_port = Number(w.http_port || 80);
  web.https_port = Number(w.https_port || 443);
  web.workers = String(w.workers ?? "1");
  web.secret = w.secret || "";
  web.regenerate_secret = false;
  const x = services.value.xray?.config || {};
  xr.release = x.release || "v26.10.31";
  xr.port = Number(x.port || 443);
  xr.transport = x.transport || "raw";
  xr.security = x.security || "reality";
  xr.flow = x.flow || "";
  xr.sni = x.sni || "dl.google.com";
  xr.fingerprint = x.fingerprint || "firefox";
  xr.alpn = x.alpn || "h2";
  xr.xhttp_mode = x.xhttp_mode || "stream-one";
  xr.xhttp_host = x.xhttp_host || "www.googletagmanager.com";
  xr.xhttp_path = x.xhttp_path || "/";
  xr.xhttp_uplink_method = x.xhttp_uplink_method || "POST";
  xr.xhttp_disable_grpc = x.xhttp_disable_grpc !== false;
  xr.xhttp_disable_sse = x.xhttp_disable_sse !== false;
  xr.mkcp_tti = String(x.mkcp_tti ?? "50");
  xr.mkcp_mtu = String(x.mkcp_mtu ?? "1350");
  xr.mkcp_uplink_capacity = String(x.mkcp_uplink_capacity ?? "5");
  xr.mkcp_downlink_capacity = String(x.mkcp_downlink_capacity ?? "20");
  xr.mkcp_cwnd_multiplier = String(x.mkcp_cwnd_multiplier ?? "1");
  xr.mkcp_max_sending_window = String(x.mkcp_max_sending_window ?? "");
}

watch(
  () => [
    selected.value,
    JSON.stringify(services.value.xray?.config || {}),
    JSON.stringify(services.value.cloudflare?.config || {}),
    JSON.stringify(services.value.telegram_mt?.config || {}),
    JSON.stringify(services.value.telegram_web?.config || {}),
  ],
  () => {
    resetForms();
    error.value = "";
    resultText.value = "";
  },
  { immediate: true },
);
watch(
  () => [xr.transport, xr.security],
  () => {
    if (xr.transport === "mkcp" && xr.security === "reality") xr.security = "none";
    if (xr.transport !== "raw" || xr.security === "none") xr.flow = "";
  },
);
watch(selected, () => {
  stopLogAutoRefresh();
  logsOpen.value = false;
});

function healthClass(s: any) {
  const h = s?.health || "missing";
  return h === "running" || h === "healthy" ? "online" : h === "missing" ? "offline" : "warn";
}
function healthLabel(s: any) {
  const h = s?.health || "missing";
  return { running: "Running", healthy: "Healthy", stopped: "Stopped", missing: "Not installed", unhealthy: "Unhealthy" }[h as string] || h;
}
function selectService(id: string) {
  ws.selectedService = id;
}

function bodyFor(service: string): Record<string, any> {
  if (service === "cloudflare") {
    const body: Record<string, any> = {
      enabled: cf.enabled,
      account_id: cf.account_id,
      worker_name: cf.worker_name,
      worker_host: cf.worker_host,
      worker_edge_ip: cf.worker_edge_ip,
      ws_path: cf.ws_path,
      origin_port: Number(cf.origin_port) || 8080,
      origin_host: cf.origin_host,
    };
    if (cf.api_token) body.api_token = cf.api_token;
    return body;
  }
  if (service === "telegram_mt") {
    return {
      port: Number(mt.port),
      transport_mode: mt.transport_mode,
      tls_domain: mt.tls_domain,
      public_host: mt.public_host,
      tag: mt.tag,
      workers_mode: mt.workers_mode,
      workers: mt.workers,
      secret: mt.secret,
      regenerate_secret: mt.regenerate_secret,
    };
  }
  if (service === "xray") {
    return {
      release: xr.release,
      port: Number(xr.port),
      transport: xr.transport,
      security: xr.security,
      flow: xr.flow,
      sni: xr.sni,
      fingerprint: xr.fingerprint,
      alpn: xr.alpn,
      xhttp_mode: xr.xhttp_mode,
      xhttp_host: xr.xhttp_host,
      xhttp_path: xr.xhttp_path,
      xhttp_uplink_method: xr.xhttp_uplink_method,
      xhttp_disable_grpc: xr.xhttp_disable_grpc,
      xhttp_disable_sse: xr.xhttp_disable_sse,
      mkcp_tti: xr.mkcp_tti,
      mkcp_mtu: xr.mkcp_mtu,
      mkcp_uplink_capacity: xr.mkcp_uplink_capacity,
      mkcp_downlink_capacity: xr.mkcp_downlink_capacity,
      mkcp_cwnd_multiplier: xr.mkcp_cwnd_multiplier,
      mkcp_max_sending_window: xr.mkcp_max_sending_window,
    };
  }
  return {
    hostname: web.hostname,
    acme_email: web.acme_email,
    carrier_mode: web.carrier_mode,
    http_port: Number(web.http_port),
    https_port: Number(web.https_port),
    workers: web.workers,
    secret: web.secret,
    regenerate_secret: web.regenerate_secret,
  };
}

function validateService(service: string): string {
  if (service === "telegram_web") {
    if (!web.hostname.trim() || !web.acme_email.trim()) {
      return "Telegram Web proxy requires a hostname and ACME email. Fill both fields and save before installing.";
    }
  }
  if (service === "cloudflare") {
    if (!cf.worker_name.trim() || !cf.account_id.trim()) return "Cloudflare Worker name and Account ID are required.";
  }
  if (service === "xray") {
    const port = Number(xr.port);
    if (!Number.isInteger(port) || port < 1 || port > 65535) return "Xray port must be 1–65535.";
    if (!xr.sni.trim()) return "Xray SNI/site is required.";
    if (xr.transport === "mkcp" && xr.security === "reality") return "REALITY is not supported with mKCP; choose TLS or None.";
  }
  return "";
}

async function saveForm(silent = false): Promise<boolean> {
  error.value = "";
  const service = selected.value;
  if (!["cloudflare", "telegram_mt", "telegram_web", "xray"].includes(service)) return true;
  const validation = validateService(service);
  if (validation) {
    error.value = validation;
    if (!silent) ui.toast(validation, "warn");
    return false;
  }
  saving.value = true;
  try {
    await ws.updateServiceConfig(service, bodyFor(service));
    if (!silent) {
      ui.toast("Settings saved");
      resultText.value = "Settings saved";
    }
    return true;
  } catch (err: any) {
    error.value = err?.message || String(err);
    ui.toast("Save failed: " + error.value, "err");
    return false;
  } finally {
    saving.value = false;
  }
}

async function runAction(action: string) {
  error.value = "";
  resultText.value = "";
  const service = selected.value;
  if (action === "logs") {
    await viewLogs();
    return;
  }
  if (["install", "configure", "apply", "reinstall", "deploy-cloudflare", "test-cloudflare"].includes(action)) {
    if (["telegram_web", "telegram_mt", "cloudflare", "xray"].includes(service)) {
      const ok = await saveForm(true);
      if (!ok) return;
    }
  }
  busyAction.value = action;
  try {
    const { job, result } = await ws.runServiceAction(service, action);
    resultText.value = `Done${job ? ` (job #${job.id})` : ""}`;
    if (action === "deploy-cloudflare" && result) {
      resultText.value = `Worker deployed · ${result.worker_host || "Cloudflare"}`;
      ui.toast("Cloudflare Worker deployed");
    } else if (action === "test-cloudflare" && result) {
      resultText.value = result.ok ? `Worker healthy (${result.status})` : `Worker unhealthy: ${result.body || result.status}`;
      ui.toast(result.ok ? "Worker test passed" : "Worker test failed", result.ok ? "ok" : "warn");
    } else {
      ui.toast(`Service action "${action}" completed`);
    }
  } catch (err: any) {
    error.value = err?.message || String(err);
    ui.toast("Action failed: " + error.value, "err");
  } finally {
    busyAction.value = "";
  }
}

function stopLogAutoRefresh() {
  if (logTimer) {
    clearInterval(logTimer);
    logTimer = 0;
  }
}
async function viewLogs() {
  const service = selected.value;
  logsOpen.value = true;
  await ws.loadLogs(service);
  stopLogAutoRefresh();
  logTimer = window.setInterval(() => {
    if (logsOpen.value && document.visibilityState === "visible") ws.loadLogs(service, true);
  }, 2500);
}
function closeLogs() {
  stopLogAutoRefresh();
  logsOpen.value = false;
  ws.clearLogs(selected.value);
}
async function refreshLogs() {
  await ws.loadLogs(selected.value);
}
async function copyLink(link?: string) {
  if (!link) return;
  const ok = await copyText(link);
  ui.toast(ok ? "Link copied" : "Copy failed", ok ? "ok" : "err");
}
function links(s: any) {
  return s?.links || {};
}
function isLockedAction() {
  return !!lock.value || saving.value || !!busyAction.value;
}
onBeforeUnmount(() => {
  stopLogAutoRefresh();
  ws.resetLogs();
});
</script>

<template>
  <div class="services-view">
    <div class="service-tabs" role="tablist">
      <button
        v-for="id in order"
        :key="id"
        type="button"
        role="tab"
        class="service-tab"
        :class="{ 'is-active': selected === id, 'is-locked': !!jobs.activeJobFor('service', `${serverId}:${id}`) || !!serverLock }"
        @click="selectService(id)"
      >
        <span class="service-icon small"><AppIcon :name="SERVICE_ICONS[id] || 'layers'" :size="16" /></span>
        <span class="service-tab-text"><b>{{ services[id]?.label || id }}</b><small>{{ services[id]?.container || "" }}</small></span>
        <span v-if="jobs.activeJobFor('service', `${serverId}:${id}`) || serverLock" class="badge warn">{{ Math.round(Number((jobs.activeJobFor('service', `${serverId}:${id}`) || serverLock)?.progress) || 0) }}%</span>
        <span v-else class="badge" :class="healthClass(services[id])">{{ healthLabel(services[id]) }}</span>
      </button>
    </div>

    <article v-if="svc.id" class="card service-card" :class="{ 'is-locked': !!lock }">
      <div v-if="lock" class="job-progress-wrap">
        <span class="badge warn"><AppIcon name="lock" :size="12" /> Locked · {{ lock.message || lock.action }}</span>
        <div class="job-progress small"><div class="job-progress-fill" :style="{ width: `${Number(lock.progress) || 0}%` }"></div></div>
      </div>
      <header class="service-head">
        <div class="service-icon"><AppIcon :name="SERVICE_ICONS[selected] || 'layers'" :size="20" /></div>
        <div class="service-title">
          <h3>{{ svc.label }}</h3>
          <p>{{ svc.description }}</p>
        </div>
        <span class="badge" :class="healthClass(svc)">{{ healthLabel(svc) }}</span>
      </header>
      <div class="service-meta">
        <span>Container</span><b class="mono">{{ svc.container || "—" }}</b>
        <span v-if="svc.ports">Ports</span><b v-if="svc.ports" class="mono">{{ svc.ports }}</b>
        <span>Status</span><b class="mono">{{ svc.status || "—" }}</b>
      </div>

      <div v-if="selected === 'awg' || selected === 'xray'" class="service-info">
        <template v-if="selected === 'awg'">
          <span>Port</span><b class="mono">{{ ws.detail?.listen_port || "—" }}</b>
          <span>Endpoint</span><b class="mono">{{ ws.server?.client_endpoint_host || ws.server?.ssh_host || "—" }}:{{ ws.server?.client_endpoint_port || ws.detail?.listen_port || "—" }}</b>
        </template>
        <template v-else>
          <span>Port</span><b class="mono">{{ ws.detail?.xray?.port || "—" }}</b>
          <span>Transport</span><b class="mono">{{ ws.detail?.xray?.transport || ws.detail?.xray?.network || "—" }}</b>
          <span>SNI</span><b class="mono">{{ ws.detail?.xray?.sni || "—" }}</b>
          <span>Security</span><b class="mono">{{ ws.detail?.xray?.security || "—" }}</b>
          <span>Flow</span><b class="mono">{{ ws.detail?.xray?.flow || "—" }}</b>
          <span>Fingerprint</span><b class="mono">{{ ws.detail?.xray?.fingerprint || "—" }}</b>
        </template>
      </div>

      <form v-if="selected === 'cloudflare'" class="form-grid svc-form" @submit.prevent="saveForm()">
        <label class="check-label form-span"><input v-model="cf.enabled" type="checkbox" /> Use Cloudflare Worker for Xray configs</label>
        <label>Cloudflare API token
          <input v-model="cf.api_token" type="password" autocomplete="new-password" :placeholder="svc.config?.has_token ? `Saved token …${svc.config?.token_hint || ''} (leave blank to keep)` : 'Cloudflare API token'" />
        </label>
        <label>Account ID<input v-model="cf.account_id" placeholder="32-character account ID" /></label>
        <label>Worker name or ID<input v-model="cf.worker_name" placeholder="my-vpn-worker" /></label>
        <label>Worker hostname<input v-model="cf.worker_host" placeholder="name.subdomain.workers.dev" /></label>
        <label>Worker edge IP override<input v-model="cf.worker_edge_ip" placeholder="Optional, e.g. 104.18.12.15" /></label>
        <label>WebSocket path<input v-model="cf.ws_path" placeholder="/ws-..." /></label>
        <label>Origin port<input v-model.number="cf.origin_port" type="number" min="1" max="65535" /></label>
        <label>Origin hostname (Worker → VPS)<input v-model="cf.origin_host" placeholder="203-0-113-10.sslip.io" /></label>
        <div class="form-actions form-span">
          <button type="submit" class="primary-btn small" :disabled="isLockedAction()"><AppIcon name="save" :size="14" /> Save Cloudflare settings</button>
        </div>
        <p class="hint form-span">
          Deploying a Worker requires a Cloudflare API token with <b>Account → Workers Scripts → Edit</b> plus access to the configured account. Test checks <code>https://&lt;worker_host&gt;/health</code> for <code>worker-ok</code>.
        </p>
      </form>

      <div v-else-if="selected === 'dns'" class="service-info">
        <span>Network</span><b class="mono">{{ svc.config?.network || "amnezia-dns-net" }}</b>
        <span>Internal IP</span><b class="mono">{{ svc.config?.ip || "172.29.172.254" }}</b>
      </div>

      <form v-else-if="selected === 'xray'" class="form-grid svc-form" @submit.prevent="saveForm()">
        <label>Port<input v-model.number="xr.port" type="number" min="1" max="65535" /></label>
        <label>Transport
          <select v-model="xr.transport">
            <option value="raw">RAW (TCP)</option>
            <option value="xhttp">XHTTP</option>
            <option value="mkcp">mKCP</option>
          </select>
        </label>
        <label>Security
          <select v-model="xr.security">
            <option value="reality">REALITY</option>
            <option value="tls">TLS</option>
            <option value="none">None</option>
          </select>
        </label>
        <label>Flow
          <select v-model="xr.flow" :disabled="xr.transport !== 'raw' || xr.security === 'none'">
            <option value="">Empty</option>
            <option value="xtls-rprx-vision">xtls-rprx-vision</option>
            <option value="xtls-rprx-vision-udp443">xtls-rprx-vision-udp443</option>
          </select>
        </label>
        <label>SNI / REALITY site<input v-model="xr.sni" placeholder="dl.google.com" /></label>
        <label>Fingerprint
          <select v-model="xr.fingerprint">
            <option v-for="fp in xrayFingerprints" :key="fp" :value="fp">{{ fp }}</option>
          </select>
        </label>
        <label>ALPN
          <select v-model="xr.alpn">
            <option value="h2">h2</option>
            <option value="http/1.1">http/1.1</option>
            <option value="h2,http/1.1">h2,http/1.1</option>
          </select>
        </label>
        <label>Xray release tag<input v-model="xr.release" placeholder="v26.10.31" /></label>

        <template v-if="xr.transport === 'xhttp'">
          <label>XHTTP mode
            <select v-model="xr.xhttp_mode">
              <option value="auto">Auto</option>
              <option value="packet-up">Packet-up</option>
              <option value="stream-up">Stream-up</option>
              <option value="stream-one">Stream-one</option>
            </select>
          </label>
          <label>XHTTP host<input v-model="xr.xhttp_host" placeholder="www.googletagmanager.com" /></label>
          <label>XHTTP path<input v-model="xr.xhttp_path" placeholder="/" /></label>
          <label>Uplink HTTP method
            <select v-model="xr.xhttp_uplink_method">
              <option value="POST">POST</option>
              <option value="PUT">PUT</option>
              <option value="PATCH">PATCH</option>
            </select>
          </label>
          <label class="check-label"><input v-model="xr.xhttp_disable_grpc" type="checkbox" /> Disable gRPC header</label>
          <label class="check-label"><input v-model="xr.xhttp_disable_sse" type="checkbox" /> Disable SSE header</label>
        </template>

        <template v-if="xr.transport === 'mkcp'">
          <label>TTI (10–100 ms)<input v-model="xr.mkcp_tti" type="number" min="10" max="100" /></label>
          <label>MTU (576–1460)<input v-model="xr.mkcp_mtu" type="number" min="576" max="1460" /></label>
          <label>Uplink capacity<input v-model="xr.mkcp_uplink_capacity" type="number" min="0" /></label>
          <label>Downlink capacity<input v-model="xr.mkcp_downlink_capacity" type="number" min="0" /></label>
          <label>CWND multiplier<input v-model="xr.mkcp_cwnd_multiplier" type="number" min="1" /></label>
          <label>Max sending window<input v-model="xr.mkcp_max_sending_window" placeholder="Optional, >= MTU" /></label>
        </template>

        <p v-if="xr.security === 'tls'" class="hint form-span">
          TLS uses a self-signed certificate in <code>/opt/amnezia/xray</code>; its SHA-256 fingerprint is pinned in generated client configs.
        </p>
        <div class="form-actions form-span">
          <button type="submit" class="primary-btn small" :disabled="isLockedAction()"><AppIcon name="save" :size="14" /> Save Xray settings</button>
        </div>
        <p class="hint form-span">
          Modes follow the Amnezia client: RAW/XHTTP/mKCP transport, REALITY/TLS/None security, vision flow, XHTTP and mKCP tuning.
          Saving stores settings locally; use <b>Apply config / restart</b> to write <code>server.json</code> and recreate the container.
        </p>
      </form>

      <form v-else-if="selected === 'telegram_mt'" class="form-grid svc-form" @submit.prevent="saveForm()">
        <label>Port<input v-model.number="mt.port" type="number" min="1" max="65535" /></label>
        <label>Transport
          <select v-model="mt.transport_mode"><option value="standard">Standard MTProto</option><option value="faketls">FakeTLS</option></select>
        </label>
        <label>FakeTLS domain<input v-model="mt.tls_domain" /></label>
        <label>Public host (for links)<input v-model="mt.public_host" /></label>
        <label>Promoted channel tag (32 hex, optional)<input v-model="mt.tag" /></label>
        <label>Workers mode
          <select v-model="mt.workers_mode"><option value="auto">Auto</option><option value="manual">Manual</option></select>
        </label>
        <label>Workers (manual)<input v-model="mt.workers" type="number" min="0" max="19" /></label>
        <label>Secret (32 hex)<input v-model="mt.secret" /></label>
        <label class="check-label form-span"><input v-model="mt.regenerate_secret" type="checkbox" /> Regenerate secret on save</label>
        <div class="form-actions form-span">
          <button type="submit" class="primary-btn small" :disabled="isLockedAction()"><AppIcon name="save" :size="14" /> Save MTProxy settings</button>
        </div>
        <div v-if="links(svc).tg_link || links(svc).tme_link" class="service-links form-span">
          <div v-if="links(svc).tg_link" class="link-row"><span>tg link</span><code>{{ links(svc).tg_link }}</code><button type="button" class="ghost-btn small" @click="copyLink(links(svc).tg_link)"><AppIcon name="copy" :size="13" /></button></div>
          <div v-if="links(svc).tme_link" class="link-row"><span>t.me link</span><code>{{ links(svc).tme_link }}</code><button type="button" class="ghost-btn small" @click="copyLink(links(svc).tme_link)"><AppIcon name="copy" :size="13" /></button></div>
        </div>
      </form>

      <form v-else-if="selected === 'telegram_web'" class="form-grid svc-form" @submit.prevent="saveForm()">
        <p class="hint form-span">
          Telegram Web proxy (TProxy + Caddy) needs a domain pointing to this server and ports 80/443 reachable for ACME certificates.
          <template v-if="ws.detail?.xray?.ok"> Xray currently uses TCP 443; choose a different <b>HTTPS port</b> or move Xray before installing.</template>
        </p>
        <label>Hostname (domain)<input v-model="web.hostname" placeholder="proxy.example.com" /></label>
        <label>ACME email<input v-model="web.acme_email" placeholder="you@example.com" /></label>
        <label>Carrier mode
          <select v-model="web.carrier_mode">
            <option value="https">HTTPS</option><option value="https-lanes">HTTPS lanes</option>
            <option value="websocket">WebSocket</option><option value="websocket-lanes">WebSocket lanes</option>
          </select>
        </label>
        <label>HTTP port<input v-model.number="web.http_port" type="number" min="1" max="65535" /></label>
        <label>HTTPS port<input v-model.number="web.https_port" type="number" min="1" max="65535" /></label>
        <label>Workers<input v-model="web.workers" type="number" min="1" max="32" /></label>
        <label>Secret (32 hex)<input v-model="web.secret" /></label>
        <label class="check-label form-span"><input v-model="web.regenerate_secret" type="checkbox" /> Regenerate secret on save</label>
        <div class="form-actions form-span">
          <button type="submit" class="primary-btn small" :disabled="isLockedAction()"><AppIcon name="save" :size="14" /> Save Telegram Web settings</button>
        </div>
        <div v-if="links(svc).tg_link || links(svc).tme_link" class="service-links form-span">
          <div v-if="links(svc).tg_link" class="link-row"><span>tg link</span><code>{{ links(svc).tg_link }}</code><button type="button" class="ghost-btn small" @click="copyLink(links(svc).tg_link)"><AppIcon name="copy" :size="13" /></button></div>
          <div v-if="links(svc).tme_link" class="link-row"><span>t.me link</span><code>{{ links(svc).tme_link }}</code><button type="button" class="ghost-btn small" @click="copyLink(links(svc).tme_link)"><AppIcon name="copy" :size="13" /></button></div>
        </div>
      </form>

      <div v-if="error" class="form-error service-message"><AppIcon name="alert" :size="15" /> {{ error }}</div>
      <div v-if="resultText" class="hint service-message"><AppIcon name="check" :size="14" /> {{ resultText }}</div>

      <div class="service-actions">
        <template v-if="selected === 'cloudflare'">
          <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('apply')"><AppIcon name="rotate" :size="14" /> Sync origin</button>
          <button class="primary-btn small" :disabled="isLockedAction()" @click="runAction('deploy-cloudflare')"><AppIcon :name="busyAction === 'deploy-cloudflare' ? 'refresh' : 'cloud'" :size="14" :class="{ spin: busyAction === 'deploy-cloudflare' }" /> Sync &amp; Deploy Worker</button>
          <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('test-cloudflare')"><AppIcon name="activity" :size="14" /> Test Worker</button>
          <button v-if="svc.exists" class="ghost-btn small" :disabled="isLockedAction()" @click="runAction(svc.running ? 'stop' : 'start')"><AppIcon :name="svc.running ? 'stop' : 'play'" :size="14" /> {{ svc.running ? "Stop origin" : "Start origin" }}</button>
          <button v-if="svc.exists" class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('restart')"><AppIcon name="rotate" :size="14" /> Restart origin</button>
          <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('logs')"><AppIcon name="terminal" :size="14" /> Logs</button>
        </template>
        <template v-else-if="selected === 'awg' || selected === 'xray'">
          <button
            class="primary-btn small"
            :disabled="isLockedAction()"
            @click="runAction(selected === 'xray' && svc.exists ? 'apply' : (svc.exists ? 'reinstall' : 'install'))"
          >
            <AppIcon :name="busyAction ? 'refresh' : (svc.exists ? 'rotate' : 'download')" :size="14" :class="{ spin: !!busyAction }" />
            {{ svc.exists ? (selected === "xray" ? "Apply config / restart" : "Repair / restart") : "Install" }}
          </button>
          <button v-if="selected === 'xray' && svc.exists" class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('reinstall')">
            <AppIcon :name="busyAction === 'reinstall' ? 'refresh' : 'download'" :size="14" :class="{ spin: busyAction === 'reinstall' }" /> Reinstall
          </button>
          <button class="ghost-btn small" :disabled="isLockedAction()" @click="router.push(`/servers/${serverId}/users`)"><AppIcon name="users" :size="14" /> Users &amp; configs</button>
          <template v-if="svc.exists">
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction(svc.running ? 'stop' : 'start')"><AppIcon :name="svc.running ? 'stop' : 'play'" :size="14" /> {{ svc.running ? "Stop" : "Start" }}</button>
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('restart')"><AppIcon name="rotate" :size="14" /> Restart</button>
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('logs')"><AppIcon name="terminal" :size="14" /> Logs</button>
          </template>
        </template>
        <template v-else>
          <button class="primary-btn small" :disabled="isLockedAction()" @click="runAction('install')">
            <AppIcon :name="busyAction ? 'refresh' : 'download'" :size="14" :class="{ spin: !!busyAction }" /> {{ svc.exists ? "Reconfigure / reinstall" : "Install" }}
          </button>
          <template v-if="svc.exists">
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction(svc.running ? 'stop' : 'start')"><AppIcon :name="svc.running ? 'stop' : 'play'" :size="14" /> {{ svc.running ? "Stop" : "Start" }}</button>
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('restart')"><AppIcon name="rotate" :size="14" /> Restart</button>
            <button class="ghost-btn small" :disabled="isLockedAction()" @click="runAction('logs')"><AppIcon name="terminal" :size="14" /> Logs</button>
          </template>
        </template>
      </div>

      <section v-if="logsOpen" class="service-logs-panel">
        <header>
          <div><b>{{ svc.label }} logs</b><span class="muted"> · live view, not persisted</span></div>
          <div class="log-actions">
            <span v-if="logsState?.updatedAt" class="muted">updated {{ new Date(logsState.updatedAt).toLocaleTimeString() }}</span>
            <button class="ghost-btn small" title="Refresh logs" @click="refreshLogs"><AppIcon name="refresh" :size="13" :class="{ spin: logsState?.loading }" /></button>
            <button class="ghost-btn small" title="Clear logs" @click="closeLogs"><AppIcon name="x" :size="13" /></button>
          </div>
        </header>
        <p v-if="logsState?.error" class="server-error">{{ logsState.error }}</p>
        <pre class="service-log">{{ logsState?.loading && !logsState.logs ? "Loading logs…" : (logsState?.logs || "(no logs)") }}</pre>
      </section>
    </article>
    <div v-else class="card empty-card">No service selected</div>
  </div>
</template>
