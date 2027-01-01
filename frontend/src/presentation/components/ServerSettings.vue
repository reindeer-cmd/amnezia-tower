<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { useWorkspaceStore } from "../../application/stores/workspace";
import { useServersStore } from "../../application/stores/servers";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import AppIcon from "./AppIcon.vue";

const ws = useWorkspaceStore();
const servers = useServersStore();
const jobs = useJobsStore();
const ui = useUiStore();
const router = useRouter();

const provisioning = ref(false);
const deployBusy = ref(false);
const localError = ref("");
const deployResult = ref("");
const provision = reactive({
  awg: true,
  xray: true,
  dns: true,
  telegram_mt: false,
  telegram_web: false,
  cloudflare: true,
  deploy_cloudflare: false,
});

const detail = computed<any>(() => ws.detail || {});
const server = computed<any>(() => detail.value.server || {});
const xray = computed<any>(() => detail.value.xray || {});
const cloudflare = computed<any>(() => (ws.services as any)?.services?.cloudflare || {});
const cf = computed<any>(() => cloudflare.value.config || {});
const telegramWeb = computed<any>(() => (ws.services as any)?.services?.telegram_web?.config || {});
const lock = computed(() => (ws.serverId ? jobs.activeJobFor("server", ws.serverId) : null));

const provisionLines = computed(() => {
  const results = ws.provisionResult?.results || {};
  return Object.entries(results).map(([key, r]: [string, any]) => ({
    key,
    ok: !!r.ok,
    skipped: !!r.skipped,
    text: r.error || r.message || "",
  }));
});

function setTab(tab: string) {
  router.push(`/servers/${ws.serverId}/${tab}`);
}
function editServer() {
  servers.openServerModal(server.value as any);
}
async function deleteServer() {
  if (!ws.serverId) return;
  const ok = await servers.removeServer(ws.serverId);
  if (ok) router.push("/servers");
}
async function runProvision() {
  localError.value = "";
  deployResult.value = "";
  const services: string[] = [];
  if (provision.awg) services.push("awg");
  if (provision.xray) services.push("xray");
  if (provision.dns) services.push("dns");
  if (provision.telegram_mt) services.push("telegram_mt");
  if (provision.telegram_web) services.push("telegram_web");
  if (provision.cloudflare || provision.deploy_cloudflare) services.push("cloudflare");
  if (!services.length) {
    localError.value = "Select at least one service.";
    return;
  }
  if (provision.deploy_cloudflare) {
    if (!cf.value.worker_name || !cf.value.has_token) {
      localError.value = "Configure the Cloudflare Worker name and API token in Services → Cloudflare agent before enabling Worker deploy.";
      return;
    }
  }
  if (provision.cloudflare && !xray.value.ok && services.includes("xray")) {
    /* xray will be installed first in provision order */
  }
  provisioning.value = true;
  try {
    const result = await ws.provision({ services, deploy_cloudflare: provision.deploy_cloudflare });
    await servers.load();
    const ok = !!result?.ok;
    ui.toast(ok ? "Provisioning completed" : "Provisioning finished with issues", ok ? "ok" : "warn");
  } catch (err: any) {
    localError.value = err?.message || String(err);
    ui.toast("Provisioning failed: " + localError.value, "err");
  } finally {
    provisioning.value = false;
  }
}
async function deployWorker() {
  localError.value = "";
  deployResult.value = "";
  if (!cf.value.worker_name || !cf.value.has_token) {
    localError.value = "Set the Worker name and Cloudflare API token in Services → Cloudflare agent first.";
    return;
  }
  deployBusy.value = true;
  try {
    const result = await ws.deployCloudflare();
    deployResult.value = `Deployed · ${result?.worker_host || "Cloudflare Worker"}`;
    ui.toast("Cloudflare Worker deployed");
  } catch (err: any) {
    localError.value = err?.message || String(err);
    ui.toast("Worker deploy failed", "err");
  } finally {
    deployBusy.value = false;
  }
}
async function testWorker() {
  localError.value = "";
  deployResult.value = "";
  if (!cf.value.worker_host) {
    localError.value = "Set the Worker hostname in Services → Cloudflare agent first.";
    return;
  }
  deployBusy.value = true;
  try {
    const result = await ws.testCloudflare();
    deployResult.value = result?.ok ? `Worker healthy (${result.status})` : `Worker unhealthy: ${result?.body || result?.status}`;
    ui.toast(result?.ok ? "Worker test passed" : "Worker test failed", result?.ok ? "ok" : "warn");
  } catch (err: any) {
    localError.value = err?.message || String(err);
    ui.toast("Worker test failed", "err");
  } finally {
    deployBusy.value = false;
  }
}
</script>

<template>
  <div class="settings-grid">
    <article class="card settings-card">
      <header class="card-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="server" :size="18" /></span>
          <div><h3>Server connection</h3><p>SSH and endpoint settings</p></div>
        </div>
      </header>
      <div class="summary-grid">
        <div><span class="k">SSH</span><b class="mono">{{ server.ssh_user }}@{{ server.ssh_host }}:{{ server.ssh_port }}</b></div>
        <div><span class="k">SSH authentication</span><b>{{ server.ssh_auth === "key" ? "Local SSH key" : "Password" }}</b></div>
        <div><span class="k">AWG container</span><b class="mono">{{ server.container || "—" }}</b></div>
        <div><span class="k">Xray container</span><b class="mono">{{ server.xray_container || "amnezia-xray" }}</b></div>
        <div><span class="k">AWG endpoint override</span><b class="mono">{{ server.client_endpoint_host || "—" }}{{ server.client_endpoint_port ? ":" + server.client_endpoint_port : "" }}</b></div>
        <div><span class="k">Xray endpoint override</span><b class="mono">{{ server.xray_client_endpoint_host || "—" }}{{ server.xray_client_endpoint_port ? ":" + server.xray_client_endpoint_port : "" }}</b></div>
        <div><span class="k">Client DNS</span><b class="mono">{{ server.client_dns || "—" }}</b></div>
      </div>
      <div class="settings-actions">
        <button type="button" class="primary-btn small" :disabled="!!lock" @click="editServer"><AppIcon name="edit" :size="14" /> Edit server settings</button>
        <button type="button" class="ghost-btn small danger" :disabled="!!lock" @click="deleteServer"><AppIcon name="trash" :size="14" /> Delete server</button>
      </div>
    </article>

    <article class="card settings-card">
      <header class="card-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="zap" :size="18" /></span>
          <div><h3>Provision / repair services</h3><p>Install or reconfigure selected components on this server</p></div>
        </div>
      </header>
      <div class="provision-box">
        <label class="check-label"><input v-model="provision.awg" type="checkbox" /> AmneziaWG core</label>
        <label class="check-label"><input v-model="provision.xray" type="checkbox" /> Xray core (VLESS + REALITY)</label>
        <label class="check-label"><input v-model="provision.dns" type="checkbox" /> Amnezia DNS</label>
        <label class="check-label"><input v-model="provision.telegram_mt" type="checkbox" /> Telegram MTProxy</label>
        <label class="check-label"><input v-model="provision.telegram_web" type="checkbox" /> Telegram Web proxy <small class="muted">(needs hostname + ACME in Services)</small></label>
        <label class="check-label"><input v-model="provision.cloudflare" type="checkbox" /> Sync Cloudflare origin</label>
        <label class="check-label"><input v-model="provision.deploy_cloudflare" type="checkbox" /> Also deploy Cloudflare Worker via API</label>
      </div>
      <p v-if="telegramWeb.hostname && telegramWeb.acme_email && provision.telegram_web" class="hint">
        Telegram Web will publish host ports {{ telegramWeb.http_port || 80 }}/{{ telegramWeb.https_port || 443 }}.
      </p>
      <div class="settings-actions">
        <button type="button" class="primary-btn small" :disabled="!!lock || provisioning" @click="runProvision">
          <AppIcon :name="provisioning ? 'refresh' : 'zap'" :size="14" :class="{ spin: provisioning }" />
          {{ provisioning ? "Provisioning…" : "Provision selected services" }}
        </button>
      </div>
      <div v-if="localError" class="form-error"><AppIcon name="alert" :size="15" /> {{ localError }}</div>
      <div v-if="provisionLines.length" class="provision-results">
        <div v-for="line in provisionLines" :key="line.key" class="provision-line" :class="{ ok: line.ok, skipped: line.skipped && !line.ok }">
          <AppIcon :name="line.ok ? 'check' : line.skipped ? 'info' : 'alert'" :size="14" />
          <b>{{ line.key }}</b>
          <span>{{ line.text }}</span>
        </div>
      </div>
    </article>

    <article class="card settings-card settings-span">
      <header class="card-head">
        <div class="head-with-icon">
          <span class="icon-tile"><AppIcon name="cloud" :size="18" /></span>
          <div><h3>Cloudflare Worker</h3><p>Deploy and verify the Xray WebSocket front</p></div>
        </div>
        <span class="badge" :class="cf.enabled && cf.config_ready ? 'online' : cf.has_token && cf.worker_name ? 'warn' : 'offline'">
          {{ cf.enabled && cf.config_ready ? "Worker mode active" : cf.has_token && cf.worker_name ? "Configured, disabled" : "Incomplete config" }}
        </span>
      </header>
      <div class="summary-grid">
        <div><span class="k">Account ID</span><b class="mono">{{ cf.account_id || "—" }}</b></div>
        <div><span class="k">Worker name</span><b class="mono">{{ cf.worker_name || "—" }}</b></div>
        <div><span class="k">Worker host</span><b class="mono">{{ cf.worker_host || "—" }}</b></div>
        <div><span class="k">WebSocket path</span><b class="mono">{{ cf.ws_path || "—" }}</b></div>
        <div><span class="k">Origin</span><b class="mono">{{ cf.origin_host || "—" }}:{{ cf.origin_port || 8080 }}</b></div>
        <div><span class="k">API token</span><b>{{ cf.has_token ? `Saved …${cf.token_hint || ""}` : "Not set" }}</b></div>
      </div>
      <div class="settings-actions">
        <button type="button" class="ghost-btn small" :disabled="!!lock" @click="setTab('services')"><AppIcon name="edit" :size="14" /> Edit Cloudflare settings</button>
        <button type="button" class="primary-btn small" :disabled="!!lock || deployBusy" @click="deployWorker">
          <AppIcon :name="deployBusy ? 'refresh' : 'cloud'" :size="14" :class="{ spin: deployBusy }" /> Deploy Worker
        </button>
        <button type="button" class="ghost-btn small" :disabled="!!lock || deployBusy" @click="testWorker"><AppIcon name="activity" :size="14" /> Test Worker</button>
      </div>
      <p class="hint">Deploy requires a token with Account → Workers Scripts → Edit. If the deploy fails with “No access to the specified resource”, update the token in Services → Cloudflare agent or deploy the Worker manually.</p>
      <div v-if="deployResult" class="hint service-message"><AppIcon name="check" :size="14" /> {{ deployResult }}</div>
      <div v-if="localError" class="form-error"><AppIcon name="alert" :size="15" /> {{ localError }}</div>
    </article>
  </div>
</template>
