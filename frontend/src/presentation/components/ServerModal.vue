<script setup lang="ts">
import { reactive, watch } from "vue";
import { useRouter } from "vue-router";
import { useServersStore } from "../../application/stores/servers";
import { useWorkspaceStore } from "../../application/stores/workspace";
import BaseModal from "./BaseModal.vue";
import AppIcon from "./AppIcon.vue";

const servers = useServersStore();
const workspace = useWorkspaceStore();
const router = useRouter();

const form = reactive({
  name: "",
  ssh_host: "",
  ssh_port: 22,
  ssh_user: "root",
  ssh_auth: "password" as "password" | "key",
  ssh_password: "",
  container: "amnezia-awg2",
  client_endpoint_host: "",
  client_endpoint_port: "" as number | string,
  xray_container: "amnezia-xray",
  xray_client_endpoint_host: "",
  xray_client_endpoint_port: "" as number | string,
  client_dns: "1.1.1.1, 8.8.8.8",
});
const provision = reactive({
  awg: true,
  xray: true,
  dns: true,
  telegram_mt: true,
  cloudflare: true,
});

watch(
  () => servers.modalOpen,
  (open) => {
    if (!open) return;
    const s: any = servers.editingServer;
    form.name = s?.name || "";
    form.ssh_host = s?.ssh_host || "";
    form.ssh_port = s?.ssh_port || 22;
    form.ssh_user = s?.ssh_user || "root";
    form.ssh_auth = s?.ssh_auth === "key" || (s && s.ssh_auth === undefined && s.has_password === false) ? "key" : "password";
    form.ssh_password = "";
    form.container = s?.container || "amnezia-awg2";
    form.client_endpoint_host = s?.client_endpoint_host || "";
    form.client_endpoint_port = s?.client_endpoint_port || "";
    form.xray_container = s?.xray_container || "amnezia-xray";
    form.xray_client_endpoint_host = s?.xray_client_endpoint_host || "";
    form.xray_client_endpoint_port = s?.xray_client_endpoint_port || "";
    form.client_dns = s?.client_dns || "1.1.1.1, 8.8.8.8";
    provision.awg = true;
    provision.xray = true;
    provision.dns = true;
    provision.telegram_mt = true;
    provision.cloudflare = true;
  },
);

async function submit() {
  const editing = servers.editingServer;
  const editingAuth = editing ? (editing.ssh_auth || (editing.has_password === false ? "key" : "password")) : null;
  if (form.ssh_auth === "password" && !form.ssh_password && editingAuth !== "password") {
    servers.formError = editing
      ? "Enter an SSH password to switch this server back to password authentication"
      : "SSH password is required when using password authentication";
    return;
  }
  const payload: Record<string, any> = {
    name: form.name.trim(),
    ssh_host: form.ssh_host.trim(),
    ssh_port: Number(form.ssh_port) || 22,
    ssh_user: form.ssh_user.trim(),
    ssh_auth: form.ssh_auth,
    container: form.container.trim() || "amnezia-awg2",
    client_endpoint_host: form.client_endpoint_host.trim(),
    client_endpoint_port: form.client_endpoint_port ? Number(form.client_endpoint_port) : null,
    xray_container: form.xray_container.trim() || "amnezia-xray",
    xray_client_endpoint_host: form.xray_client_endpoint_host.trim(),
    xray_client_endpoint_port: form.xray_client_endpoint_port ? Number(form.xray_client_endpoint_port) : null,
    client_dns: form.client_dns.trim(),
  };
  if (form.ssh_auth === "password" && form.ssh_password) payload.ssh_password = form.ssh_password;
  const selected = Object.entries(provision)
    .filter(([, checked]) => checked)
    .map(([svc]) => svc);
  try {
    const id = await servers.saveServer(payload, editing ? [] : selected);
    if (editing && workspace.serverId === editing.id) await workspace.refresh();
    if (!editing && id) await router.push(`/servers/${id}/dashboard`);
  } catch {
    /* formError set in store */
  }
}
</script>

<template>
  <BaseModal :open="servers.modalOpen" :title="servers.editingServer ? 'Edit server' : 'Add server'" wide @close="servers.closeServerModal()">
    <form class="form-grid" @submit.prevent="submit">
      <label>Server name<input v-model="form.name" required placeholder="My Amnezia server" /></label>
      <label>SSH host / IP<input v-model="form.ssh_host" required placeholder="203.0.113.10" /></label>
      <label>SSH port<input v-model.number="form.ssh_port" type="number" min="1" max="65535" /></label>
      <label>SSH user<input v-model="form.ssh_user" required placeholder="root" /></label>
      <div class="auth-field">
        <span class="field-label">SSH authentication</span>
        <div class="auth-options" role="radiogroup" aria-label="SSH authentication">
          <label class="check-label"><input v-model="form.ssh_auth" type="radio" value="password" /> Password</label>
          <label class="check-label"><input v-model="form.ssh_auth" type="radio" value="key" /> Local SSH key (no password)</label>
        </div>
      </div>
      <label v-if="form.ssh_auth === 'password'">SSH password<input v-model="form.ssh_password" type="password" :placeholder="servers.editingServer && servers.editingServer.ssh_auth !== 'key' && servers.editingServer.has_password !== false ? 'Leave empty to keep current password' : 'SSH password'" autocomplete="new-password" /></label>
      <p v-if="form.ssh_auth === 'key'" class="hint form-span">
        Uses your local system <code>~/.ssh</code> keys (mounted read-only in Docker) and an SSH agent when available. No SSH password is stored for this server.
      </p>
      <p v-else-if="servers.editingServer && (servers.editingServer.ssh_auth === 'key' || servers.editingServer.has_password === false)" class="hint form-span">
        Enter a new password to switch this server back to password authentication.
      </p>
      <label>AWG container<input v-model="form.container" /></label>
      <label>AWG endpoint override host<input v-model="form.client_endpoint_host" placeholder="Optional (e.g. relay LAN IP)" /></label>
      <label>AWG endpoint override port<input v-model="form.client_endpoint_port" type="number" min="1" max="65535" placeholder="Optional" /></label>
      <label>Xray container<input v-model="form.xray_container" /></label>
      <label>Xray endpoint override host<input v-model="form.xray_client_endpoint_host" placeholder="Optional (default: SSH host)" /></label>
      <label>Xray endpoint override port<input v-model="form.xray_client_endpoint_port" type="number" min="1" max="65535" placeholder="Optional (default: 443)" /></label>
      <label>Client DNS<input v-model="form.client_dns" /></label>

      <div v-if="!servers.editingServer" class="provision-box form-span">
        <div class="provision-title">Provision on fresh server</div>
        <label class="check-label"><input v-model="provision.awg" type="checkbox" /> AmneziaWG core</label>
        <label class="check-label"><input v-model="provision.xray" type="checkbox" /> Xray core (VLESS + REALITY)</label>
        <label class="check-label"><input v-model="provision.dns" type="checkbox" /> Amnezia DNS</label>
        <label class="check-label"><input v-model="provision.telegram_mt" type="checkbox" /> Telegram MTProxy</label>
        <label class="check-label"><input v-model="provision.cloudflare" type="checkbox" /> Cloudflare origin sync</label>
      </div>

      <div v-if="servers.formError" class="form-error form-span"><AppIcon name="alert" :size="15" /> {{ servers.formError }}</div>
      <div class="modal-actions form-span">
        <button type="button" class="ghost-btn" :disabled="servers.saving" @click="servers.closeServerModal()">Cancel</button>
        <button type="submit" class="primary-btn" :disabled="servers.saving">
          <AppIcon :name="servers.saving ? 'refresh' : 'save'" :size="15" :class="{ spin: servers.saving }" />
          {{ servers.saving ? servers.savingLabel || "Saving…" : servers.editingServer ? "Test & save" : "Test, save & provision" }}
        </button>
      </div>
    </form>
  </BaseModal>
</template>
