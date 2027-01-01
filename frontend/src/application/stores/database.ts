import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { DatabaseInfo } from "../../domain/types";
import { useJobsStore } from "./jobs";
import { useUiStore } from "./ui";

export const useDatabaseStore = defineStore("database", {
  state: () => ({
    info: null as DatabaseInfo | null,
    loading: false,
    error: "",
  }),
  actions: {
    async load() {
      this.loading = true;
      try {
        const data = await api.database.info();
        this.info = data.database;
        this.error = "";
      } catch (err: any) {
        this.error = err?.message || String(err);
        this.info = { app_id: "amnezia-tower", schema_version: 0, current_schema_version: 0, compatible: false };
      } finally {
        this.loading = false;
      }
    },
    async exportDatabase() {
      const ui = useUiStore();
      try {
        await api.database.export();
        ui.toast("Tower database exported");
      } catch (err: any) {
        ui.toast("Export failed: " + (err?.message || err), "err");
      }
    },
    async importDatabase(file: File) {
      const ui = useUiStore();
      const jobs = useJobsStore();
      const current = this.info?.current_schema_version || "current";
      if (!confirm(`Import "${file.name}"? This replaces the current tower database. It must be an Amnezia Tower DB with schema version v${current} or newer.`)) {
        return false;
      }
      try {
        const done = await jobs.submitAndWait(api.database.importFile(file), 180000);
        if (done.status !== "success") throw new Error(done.error || "Import failed");
        const res = done.result || {};
        ui.toast(`Database imported (schema v${res.schema_version || current}). Reloading…`);
        window.setTimeout(() => window.location.reload(), 700);
        return true;
      } catch (err: any) {
        ui.toast("Import failed: " + (err?.message || err), "err");
        return false;
      }
    },
  },
});
