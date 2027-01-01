<script setup lang="ts">
import { computed } from "vue";
import { useUiStore } from "../../application/stores/ui";
import { copyText, downloadText } from "../../infrastructure/api";
import { safeFileName } from "../../domain/format";
import AppIcon from "./AppIcon.vue";
import BaseModal from "./BaseModal.vue";

const ui = useUiStore();
const state = computed(() => ui.configModal);
const cfg = computed(() => state.value?.config || {});
const user = computed(() => state.value?.user || {});
const isXray = computed(() => state.value?.protocol === "xray" || cfg.value.protocol === "xray");
const qrList = computed<string[]>(() => {
  const c = cfg.value;
  if (Array.isArray(c.qr_svgs) && c.qr_svgs.length) return c.qr_svgs;
  if (c.qr_svg) return [c.qr_svg];
  return [];
});
const title = computed(() => {
  const u = user.value;
  const name = u.name || u.allowed_ip || u.clientId || u.client_id || "";
  return `Config — ${name}`;
});
const viaCloudflare = computed(() => cfg.value.via === "cloudflare" || cfg.value.cloudflare === true);

async function copy(value: string, label: string) {
  const ok = await copyText(value || "");
  ui.toast(ok ? `${label} copied` : "Copy failed", ok ? "ok" : "err");
}
function baseName() {
  const u = user.value;
  return safeFileName(u.name || u.allowed_ip || u.clientId || u.client_id || "client");
}
function downloadNative() {
  const c = cfg.value;
  if (isXray.value) downloadText(`${baseName()}-xray.json`, c.native_config || "", "application/json");
  else downloadText(`${baseName()}-amneziawg.conf`, c.native_config || "", "text/plain");
}
function downloadVpn() {
  const c = cfg.value;
  downloadText(`${baseName()}${isXray.value ? "-amnezia-xray.vpn" : "-amnezia-awg.vpn"}`, c.vpn_url || "", "text/plain");
}
function downloadVless() {
  downloadText(`${baseName()}-vless.txt`, cfg.value.vless_url || "", "text/plain");
}
</script>

<template>
  <BaseModal :open="!!state" :title="title" wide @close="ui.closeConfigModal()">
    <div v-if="state" class="config-layout">
      <div class="qr-panel">
        <div class="qr-group-label">Amnezia app <span class="qr-group-sub">scan all QR codes in order</span></div>
        <div v-if="qrList.length" class="qr-box">
          <div v-for="(svg, i) in qrList" :key="i" class="qr-item">
            <img :alt="`Amnezia config QR ${i + 1}`" :src="svg" />
            <span v-if="qrList.length > 1" class="qr-label">QR {{ i + 1 }} / {{ qrList.length }}</span>
          </div>
        </div>
        <div v-else class="empty">QR unavailable. Use the vpn:// key.</div>
        <p class="hint">{{ qrList.length > 1 ? `Scan all ${qrList.length} QR codes in order with the Amnezia app` : "Scan this QR with the Amnezia app" }}</p>
        <template v-if="isXray">
          <div class="qr-group-label">Native Xray app <span class="qr-group-sub">vless:// link</span></div>
          <div v-if="cfg.vless_qr_svg" class="qr-box">
            <div class="qr-item"><img alt="VLESS link QR" :src="cfg.vless_qr_svg" /></div>
          </div>
          <div v-else class="empty">VLESS QR unavailable. Copy the vless:// link.</div>
          <p class="hint">Scan with v2rayNG, NekoBox, Hiddify or another VLESS client</p>
        </template>
      </div>

      <div class="config-panel">
        <div class="config-meta">
          <template v-if="isXray">
            <div class="meta-row"><span>UUID</span><b class="mono key-break">{{ cfg.uuid || user.clientId || "" }}</b></div>
            <div class="meta-row"><span>Endpoint</span><b class="mono">{{ cfg.endpoint_host }}:{{ cfg.endpoint_port }}</b></div>
            <div class="meta-row">
              <span>Protocol</span>
              <b class="mono">{{ viaCloudflare ? "VLESS · WS · TLS · via Cloudflare Worker" : `VLESS · ${cfg.security || "reality"} · ${cfg.flow || "no flow"}` }}</b>
            </div>
            <div class="meta-row"><span>SNI</span><b class="mono">{{ cfg.sni || "—" }}</b></div>
            <div class="meta-row"><span>Fingerprint</span><b class="mono">{{ cfg.fingerprint || "firefox" }}</b></div>
            <template v-if="viaCloudflare">
              <div class="meta-row"><span>Connect IP</span><b class="mono">{{ cfg.connect_host || cfg.endpoint_host }}</b></div>
              <div class="meta-row"><span>WebSocket path</span><b class="mono key-break">{{ cfg.ws_path || "—" }}</b></div>
            </template>
            <template v-else>
              <div class="meta-row"><span>Server public key</span><b class="mono key-break">{{ cfg.server_public_key || "—" }}</b></div>
              <div class="meta-row"><span>Short ID</span><b class="mono key-break">{{ cfg.short_id || "—" }}</b></div>
            </template>
            <div class="meta-row"><span>DNS</span><b class="mono">{{ cfg.dns || "—" }}</b></div>
          </template>
          <template v-else>
            <div class="meta-row"><span>Client IP</span><b class="mono">{{ cfg.client_ip }}</b></div>
            <div class="meta-row"><span>Endpoint</span><b class="mono">{{ cfg.endpoint_host }}:{{ cfg.endpoint_port }}</b></div>
            <div class="meta-row"><span>DNS</span><b class="mono">{{ cfg.dns }}</b></div>
            <div class="meta-row"><span>Server key</span><b class="mono key-break">{{ cfg.server_public_key }}</b></div>
          </template>
        </div>

        <label class="field-label">
          <span>{{ isXray ? "Native Xray client config (JSON)" : "AmneziaWG native config" }}</span>
          <textarea readonly rows="9" :value="cfg.native_config || ''"></textarea>
        </label>
        <div class="config-buttons">
          <button type="button" class="ghost-btn" @click="copy(cfg.native_config || '', isXray ? 'Xray JSON' : 'Config')">
            <AppIcon name="copy" :size="15" /> {{ isXray ? "Copy Xray JSON" : "Copy config" }}
          </button>
          <button type="button" class="ghost-btn" @click="downloadNative">
            <AppIcon name="download" :size="15" /> {{ isXray ? "Download xray.json" : "Download .conf" }}
          </button>
        </div>

        <template v-if="isXray">
          <label class="field-label">
            <span>Native Xray share link (vless://)</span>
            <textarea readonly rows="3" :value="cfg.vless_url || ''"></textarea>
          </label>
          <div class="config-buttons">
            <button type="button" class="ghost-btn" @click="copy(cfg.vless_url || '', 'VLESS link')"><AppIcon name="copy" :size="15" /> Copy VLESS link</button>
            <button type="button" class="ghost-btn" @click="downloadVless"><AppIcon name="download" :size="15" /> Download vless.txt</button>
          </div>
        </template>

        <label class="field-label">
          <span>{{ isXray ? "Amnezia vpn:// key (for Amnezia app)" : "Amnezia vpn:// key (QR payload)" }}</span>
          <textarea readonly rows="4" :value="cfg.vpn_url || ''"></textarea>
        </label>
        <div class="config-buttons">
          <button type="button" class="ghost-btn" @click="copy(cfg.vpn_url || '', 'vpn:// key')"><AppIcon name="copy" :size="15" /> Copy vpn:// key</button>
          <button type="button" class="ghost-btn" @click="downloadVpn"><AppIcon name="download" :size="15" /> Download .vpn config</button>
        </div>
      </div>
    </div>
  </BaseModal>
</template>
