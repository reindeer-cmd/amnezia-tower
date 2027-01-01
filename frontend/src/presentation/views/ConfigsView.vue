<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useConfigPresetsStore } from "../../application/stores/configPresets";
import { useUiStore } from "../../application/stores/ui";
import { SERVICE_ICONS, SERVICE_LABELS } from "../../domain/constants";
import type { ConfigPreset } from "../../domain/types";
import AppIcon from "../components/AppIcon.vue";
import BaseModal from "../components/BaseModal.vue";
import ServiceConfigFields from "../components/ServiceConfigFields.vue";

const store = useConfigPresetsStore();
const ui = useUiStore();

const PRESET_SERVICES = ["awg", "xray", "telegram_mt", "telegram_web", "cloudflare", "dns"];
const selectedService = ref("awg");
const modalOpen = ref(false);
const editingId = ref<number | null>(null);
const saving = ref(false);
const form = reactive({
  service: "awg",
  name: "",
  description: "",
  is_default: false,
  config: {} as Record<string, any>,
});

const presets = computed<ConfigPreset[]>(() => store.forService(selectedService.value));
const editingPreset = computed(() => store.presets.find((p) => p.id === editingId.value) || null);

function serviceLabel(id: string) {
  return SERVICE_LABELS[id] || id;
}
function openCreate(service = selectedService.value) {
  editingId.value = null;
  form.service = service;
  const def = store.defaultFor(service);
  form.name = "";
  form.description = "";
  form.is_default = false;
  form.config = JSON.parse(JSON.stringify(def?.config || {}));
  modalOpen.value = true;
}
function openEdit(preset: ConfigPreset) {
  editingId.value = preset.id;
  form.service = preset.service;
  form.name = preset.name;
  form.description = preset.description || "";
  form.is_default = preset.is_default;
  form.config = JSON.parse(JSON.stringify(preset.config || {}));
  modalOpen.value = true;
}
function duplicate(preset: ConfigPreset) {
  editingId.value = null;
  form.service = preset.service;
  form.name = `${preset.name} copy`;
  form.description = preset.description || "";
  form.is_default = false;
  form.config = JSON.parse(JSON.stringify(preset.config || {}));
  modalOpen.value = true;
}
async function save() {
  if (!form.name.trim()) {
    ui.toast("Preset name is required", "warn");
    return;
  }
  saving.value = true;
  try {
    if (editingId.value) {
      await store.update(editingId.value, {
        name: form.name.trim(),
        description: form.description,
        config: JSON.parse(JSON.stringify(form.config)),
        ...(form.is_default ? { is_default: true } : {}),
      });
      ui.toast("Config preset updated");
    } else {
      await store.create({
        service: form.service,
        name: form.name.trim(),
        description: form.description,
        config: JSON.parse(JSON.stringify(form.config)),
        is_default: form.is_default,
      });
      ui.toast("Config preset created");
    }
    modalOpen.value = false;
  } catch (err: any) {
    ui.toast("Save failed: " + (err?.message || err), "err");
  } finally {
    saving.value = false;
  }
}
async function makeDefault(preset: ConfigPreset) {
  try {
    await store.setDefault(preset);
    ui.toast(`Default ${serviceLabel(preset.service)} config updated`);
  } catch (err: any) {
    ui.toast("Set default failed: " + (err?.message || err), "err");
  }
}
async function removePreset(preset: ConfigPreset) {
  if (!confirm(`Delete config preset "${preset.name}"?`)) return;
  try {
    await store.remove(preset);
    ui.toast("Config preset deleted");
  } catch (err: any) {
    ui.toast("Delete failed: " + (err?.message || err), "err");
  }
}
function summary(preset: ConfigPreset) {
  const c = preset.config || {};
  if (preset.service === "awg") {
    return [
      `Subnet ${c.subnet || "10.8.1.0/24"}`,
      c.port ? `Port ${c.port}` : "Auto port",
      `Trailers ${c.RandomTrailers || "off"}`,
    ];
  }
  if (preset.service === "xray") return [`${String(c.transport || "raw").toUpperCase()} / ${c.security || "reality"}`, `Port ${c.port || 443}`, `SNI ${c.sni || "dl.google.com"}`];
  if (preset.service === "telegram_mt") return [`Port ${c.port || 8443}`, c.transport_mode || "standard", `${c.workers_mode || "auto"} workers`];
  if (preset.service === "telegram_web") return [c.hostname || "Hostname unset", `${c.carrier_mode || "https"}`, `${c.http_port || 80}/${c.https_port || 443}`];
  if (preset.service === "cloudflare") return [c.worker_host || c.worker_name || "Worker unset", `Origin :${c.origin_port || 8080}`];
  return [c.container || "amnezia-dns"];
}

onMounted(async () => {
  await store.load();
});
</script>

<template>
  <div class="view configs-view">
    <div class="view-head view-toolbar">
      <div class="view-actions">
        <button class="ghost-btn" :disabled="store.loading" @click="store.load()">
          <AppIcon name="refresh" :size="15" :class="{ spin: store.loading }" /> Refresh
        </button>
        <button class="primary-btn" @click="openCreate()"><AppIcon name="plus" :size="15" /> Add config</button>
      </div>
    </div>

    <div class="tabs config-service-tabs" role="tablist" aria-label="Service config types">
      <button
        v-for="service in PRESET_SERVICES"
        :key="service"
        type="button"
        class="tab-btn"
        :class="{ 'is-active': selectedService === service }"
        @click="selectedService = service"
      >
        <AppIcon :name="SERVICE_ICONS[service] || 'layers'" :size="15" />
        {{ serviceLabel(service) }}
        <span class="pill-count">{{ store.forService(service).length }}</span>
      </button>
    </div>

    <div v-if="store.error" class="banner"><AppIcon name="alert" :size="16" /> Failed to load config presets: {{ store.error }}</div>

    <div v-if="!presets.length" class="card empty-card">
      No {{ serviceLabel(selectedService) }} config presets yet. Click <b>Add config</b> to create one.
    </div>
    <div v-else class="config-preset-grid">
      <article v-for="preset in presets" :key="preset.id" class="card config-preset-card" :class="{ 'is-default': preset.is_default }">
        <header class="config-preset-head">
          <div class="config-preset-title">
            <span class="icon-tile"><AppIcon :name="SERVICE_ICONS[preset.service] || 'layers'" :size="18" /></span>
            <div>
              <h3>{{ preset.name }} <span v-if="preset.is_default" class="badge online">Default</span></h3>
              <p>{{ preset.description || "No description" }}</p>
            </div>
          </div>
        </header>
        <div class="config-preset-meta">
          <span v-for="item in summary(preset)" :key="item" class="preset-chip">{{ item }}</span>
        </div>
        <footer class="config-preset-actions">
          <button class="ghost-btn small" @click="openEdit(preset)"><AppIcon name="edit" :size="14" /> Edit</button>
          <button class="ghost-btn small" @click="duplicate(preset)"><AppIcon name="copy" :size="14" /> Duplicate</button>
          <button v-if="!preset.is_default" class="ghost-btn small" @click="makeDefault(preset)"><AppIcon name="check" :size="14" /> Make default</button>
          <button class="ghost-btn small danger" :disabled="preset.is_default" :title="preset.is_default ? 'Choose another default first' : 'Delete preset'" @click="removePreset(preset)">
            <AppIcon name="trash" :size="14" /> Delete
          </button>
        </footer>
      </article>
    </div>

    <BaseModal :open="modalOpen" :title="editingId ? `Edit config — ${form.name}` : `New ${serviceLabel(form.service)} config`" wide @close="modalOpen = false">
      <form class="form-grid" @submit.prevent="save">
        <label>Name<input v-model="form.name" required maxlength="80" placeholder="e.g. Mobile default" /></label>
        <label>Description<input v-model="form.description" maxlength="500" placeholder="What is this config for?" /></label>
        <label class="check-label form-span">
          <input v-model="form.is_default" type="checkbox" :disabled="!!editingPreset?.is_default" />
          Use as default config for {{ serviceLabel(form.service) }}
          <span v-if="editingPreset?.is_default" class="muted">· already default</span>
        </label>
        <ServiceConfigFields :service="form.service" :config="form.config" />
        <div class="modal-actions form-span">
          <button type="button" class="ghost-btn" @click="modalOpen = false">Cancel</button>
          <button type="submit" class="primary-btn" :disabled="saving">
            <AppIcon :name="saving ? 'refresh' : 'save'" :size="15" :class="{ spin: saving }" /> {{ saving ? "Saving…" : "Save config" }}
          </button>
        </div>
      </form>
    </BaseModal>
  </div>
</template>
