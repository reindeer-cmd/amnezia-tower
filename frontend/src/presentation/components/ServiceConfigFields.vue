<script setup lang="ts">
import { watch } from "vue";

const props = defineProps<{
  service: string;
  config: Record<string, any>;
  showSecret?: boolean;
  secret?: string;
  regenerateSecret?: boolean;
  apiToken?: string;
  tokenPlaceholder?: string;
}>();
const emit = defineEmits<{
  "update:secret": [value: string];
  "update:regenerateSecret": [value: boolean];
  "update:apiToken": [value: string];
}>();

const xrayFingerprints = ["chrome", "firefox", "safari", "ios", "android", "edge", "360", "qq", "random"];

watch(
  () => [props.config.transport, props.config.security],
  () => {
    if (props.service !== "xray") return;
    if (props.config.transport === "mkcp" && props.config.security === "reality") props.config.security = "none";
    if (props.config.transport !== "raw" || props.config.security === "none") props.config.flow = "";
  },
);
</script>

<template>
  <template v-if="service === 'awg'">
    <label>Listen port (0 = auto)<input v-model.number="config.port" type="number" min="0" max="65535" /></label>
    <label>Subnet (CIDR)<input v-model="config.subnet" placeholder="10.8.1.0/24" /></label>
    <label>Jc (junk packets)<input v-model="config.Jc" placeholder="5" /></label>
    <label>Jmin<input v-model="config.Jmin" placeholder="10" /></label>
    <label>Jmax<input v-model="config.Jmax" placeholder="50" /></label>
    <label>S1<input v-model="config.S1" placeholder="12" /></label>
    <label>S2<input v-model="config.S2" placeholder="12" /></label>
    <label>S3<input v-model="config.S3" placeholder="12" /></label>
    <label>S4<input v-model="config.S4" placeholder="12" /></label>
    <label>H1<input v-model="config.H1" placeholder="1" /></label>
    <label>H2<input v-model="config.H2" placeholder="2" /></label>
    <label>H3<input v-model="config.H3" placeholder="3" /></label>
    <label>H4<input v-model="config.H4" placeholder="4" /></label>
    <label>RekeyAfterTime<input v-model="config.RekeyAfterTime" placeholder="100-120" /></label>
    <label>RekeyTimeout<input v-model="config.RekeyTimeout" placeholder="3-7" /></label>
    <label>RejectAfterTime<input v-model="config.RejectAfterTime" placeholder="150-180" /></label>
    <label>KeepaliveTimeout<input v-model="config.KeepaliveTimeout" placeholder="5-15" /></label>
    <label>MaxHandshakeAttempts<input v-model="config.MaxHandshakeAttempts" placeholder="15-20" /></label>
    <label>ContentPaddingAddition<input v-model="config.ContentPaddingAddition" placeholder="Optional, e.g. 10-100" /></label>
    <label>RandomTrailers
      <select v-model="config.RandomTrailers">
        <option value="off">Off (compatible)</option>
        <option value="on">On</option>
      </select>
    </label>
    <label>DisableCookies
      <select v-model="config.DisableCookies">
        <option value="off">Off</option>
        <option value="on">On</option>
      </select>
    </label>
    <label>I1 (optional signature packet)<input v-model="config.I1" /></label>
    <label>I2<input v-model="config.I2" /></label>
    <label>I3<input v-model="config.I3" /></label>
    <label>I4<input v-model="config.I4" /></label>
    <label>I5<input v-model="config.I5" /></label>
    <p class="hint form-span">Server private key and HeaderProtectionKey are generated per server and are never stored in shared presets.</p>
  </template>

  <template v-else-if="service === 'xray'">
    <label>Port<input v-model.number="config.port" type="number" min="1" max="65535" /></label>
    <label>Transport
      <select v-model="config.transport">
        <option value="raw">RAW (TCP)</option>
        <option value="xhttp">XHTTP</option>
        <option value="mkcp">mKCP</option>
      </select>
    </label>
    <label>Security
      <select v-model="config.security">
        <option value="reality">REALITY</option>
        <option value="tls">TLS</option>
        <option value="none">None</option>
      </select>
    </label>
    <label>Flow
      <select v-model="config.flow" :disabled="config.transport !== 'raw' || config.security === 'none'">
        <option value="">Empty</option>
        <option value="xtls-rprx-vision">xtls-rprx-vision</option>
        <option value="xtls-rprx-vision-udp443">xtls-rprx-vision-udp443</option>
      </select>
    </label>
    <label>SNI / REALITY site<input v-model="config.sni" placeholder="dl.google.com" /></label>
    <label>Fingerprint
      <select v-model="config.fingerprint">
        <option v-for="fp in xrayFingerprints" :key="fp" :value="fp">{{ fp }}</option>
      </select>
    </label>
    <label>ALPN
      <select v-model="config.alpn">
        <option value="h2">h2</option>
        <option value="http/1.1">http/1.1</option>
        <option value="h2,http/1.1">h2,http/1.1</option>
      </select>
    </label>
    <label>Xray release tag<input v-model="config.release" placeholder="v26.10.31" /></label>
    <template v-if="config.transport === 'xhttp'">
      <label>XHTTP mode
        <select v-model="config.xhttp_mode">
          <option value="auto">Auto</option>
          <option value="packet-up">Packet-up</option>
          <option value="stream-up">Stream-up</option>
          <option value="stream-one">Stream-one</option>
        </select>
      </label>
      <label>XHTTP host<input v-model="config.xhttp_host" placeholder="www.googletagmanager.com" /></label>
      <label>XHTTP path<input v-model="config.xhttp_path" placeholder="/" /></label>
      <label>Uplink HTTP method
        <select v-model="config.xhttp_uplink_method">
          <option value="POST">POST</option>
          <option value="PUT">PUT</option>
          <option value="PATCH">PATCH</option>
        </select>
      </label>
      <label class="check-label"><input v-model="config.xhttp_disable_grpc" type="checkbox" /> Disable gRPC header</label>
      <label class="check-label"><input v-model="config.xhttp_disable_sse" type="checkbox" /> Disable SSE header</label>
    </template>
    <template v-if="config.transport === 'mkcp'">
      <label>TTI (10–100 ms)<input v-model="config.mkcp_tti" type="number" min="10" max="100" /></label>
      <label>MTU (576–1460)<input v-model="config.mkcp_mtu" type="number" min="576" max="1460" /></label>
      <label>Uplink capacity<input v-model="config.mkcp_uplink_capacity" type="number" min="0" /></label>
      <label>Downlink capacity<input v-model="config.mkcp_downlink_capacity" type="number" min="0" /></label>
      <label>CWND multiplier<input v-model="config.mkcp_cwnd_multiplier" type="number" min="1" /></label>
      <label>Max sending window<input v-model="config.mkcp_max_sending_window" placeholder="Optional, >= MTU" /></label>
    </template>
    <p v-if="config.security === 'tls'" class="hint form-span">TLS uses a self-signed certificate in <code>/opt/amnezia/xray</code>; its SHA-256 fingerprint is pinned in generated client configs.</p>
  </template>

  <template v-else-if="service === 'telegram_mt'">
    <label>Port<input v-model.number="config.port" type="number" min="1" max="65535" /></label>
    <label>Transport
      <select v-model="config.transport_mode"><option value="standard">Standard MTProto</option><option value="faketls">FakeTLS</option></select>
    </label>
    <label>FakeTLS domain<input v-model="config.tls_domain" /></label>
    <label>Public host (for links)<input v-model="config.public_host" /></label>
    <label>Promoted channel tag (32 hex, optional)<input v-model="config.tag" /></label>
    <label>Workers mode
      <select v-model="config.workers_mode"><option value="auto">Auto</option><option value="manual">Manual</option></select>
    </label>
    <label>Workers (manual)<input v-model="config.workers" type="number" min="0" max="19" /></label>
    <template v-if="showSecret">
      <label>Secret (32 hex)<input :value="secret || ''" @input="emit('update:secret', ($event.target as HTMLInputElement).value)" /></label>
      <label class="check-label form-span"><input :checked="!!regenerateSecret" type="checkbox" @change="emit('update:regenerateSecret', ($event.target as HTMLInputElement).checked)" /> Regenerate secret on save</label>
    </template>
  </template>

  <template v-else-if="service === 'telegram_web'">
    <label>Hostname (domain)<input v-model="config.hostname" placeholder="proxy.example.com" /></label>
    <label>ACME email<input v-model="config.acme_email" placeholder="you@example.com" /></label>
    <label>Carrier mode
      <select v-model="config.carrier_mode">
        <option value="https">HTTPS</option><option value="https-lanes">HTTPS lanes</option>
        <option value="websocket">WebSocket</option><option value="websocket-lanes">WebSocket lanes</option>
      </select>
    </label>
    <label>HTTP port<input v-model.number="config.http_port" type="number" min="1" max="65535" /></label>
    <label>HTTPS port<input v-model.number="config.https_port" type="number" min="1" max="65535" /></label>
    <label>Workers<input v-model="config.workers" type="number" min="1" max="32" /></label>
    <template v-if="showSecret">
      <label>Secret (32 hex)<input :value="secret || ''" @input="emit('update:secret', ($event.target as HTMLInputElement).value)" /></label>
      <label class="check-label form-span"><input :checked="!!regenerateSecret" type="checkbox" @change="emit('update:regenerateSecret', ($event.target as HTMLInputElement).checked)" /> Regenerate secret on save</label>
    </template>
  </template>

  <template v-else-if="service === 'cloudflare'">
    <label class="check-label form-span"><input v-model="config.enabled" type="checkbox" /> Use Cloudflare Worker for Xray configs</label>
    <label v-if="showSecret">Cloudflare API token
      <input :value="apiToken || ''" type="password" autocomplete="new-password" :placeholder="tokenPlaceholder || 'Cloudflare API token'" @input="emit('update:apiToken', ($event.target as HTMLInputElement).value)" />
    </label>
    <label>Account ID<input v-model="config.account_id" placeholder="32-character account ID" /></label>
    <label>Worker name or ID<input v-model="config.worker_name" placeholder="my-vpn-worker" /></label>
    <label>Worker hostname<input v-model="config.worker_host" placeholder="name.subdomain.workers.dev" /></label>
    <label>Worker edge IP override<input v-model="config.worker_edge_ip" placeholder="Optional, e.g. 104.18.12.15" /></label>
    <label>WebSocket path<input v-model="config.ws_path" placeholder="/ws-..." /></label>
    <label>Origin port<input v-model.number="config.origin_port" type="number" min="1" max="65535" /></label>
    <label>Origin hostname (Worker → VPS)<input v-model="config.origin_host" placeholder="203-0-113-10.sslip.io" /></label>
  </template>

  <template v-else-if="service === 'dns'">
    <label>Container name<input v-model="config.container" placeholder="amnezia-dns" /></label>
  </template>
</template>
