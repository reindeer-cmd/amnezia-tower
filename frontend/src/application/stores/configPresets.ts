import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { ConfigPreset } from "../../domain/types";

export const useConfigPresetsStore = defineStore("configPresets", {
  state: () => ({
    presets: [] as ConfigPreset[],
    loading: false,
    error: "",
  }),
  getters: {
    forService: (state) => (service: string) => state.presets.filter((p) => p.service === service),
    defaultFor: (state) => (service: string) => state.presets.find((p) => p.service === service && p.is_default) || null,
  },
  actions: {
    async load(service?: string) {
      this.loading = true;
      try {
        const data = await api.configPresets.list(service);
        if (service) {
          this.presets = [...this.presets.filter((p) => p.service !== service), ...(data.presets || [])];
        } else {
          this.presets = data.presets || [];
        }
        this.error = "";
      } catch (err: any) {
        this.error = err?.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async create(body: { service: string; name: string; description?: string; config: Record<string, any>; is_default?: boolean }) {
      const data = await api.configPresets.create(body);
      await this.load(body.service);
      return data.preset;
    },
    async update(id: number, body: { name?: string; description?: string; config?: Record<string, any>; is_default?: boolean }) {
      const data = await api.configPresets.update(id, body);
      await this.load(data.preset.service);
      return data.preset;
    },
    async remove(preset: ConfigPreset) {
      await api.configPresets.remove(preset.id);
      await this.load(preset.service);
    },
    async setDefault(preset: ConfigPreset) {
      const data = await api.configPresets.setDefault(preset.id);
      await this.load(preset.service);
      return data.preset;
    },
  },
});
