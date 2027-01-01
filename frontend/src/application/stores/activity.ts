import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { Overview } from "../../domain/types";

export const useActivityStore = defineStore("activity", {
  state: () => ({
    data: null as Overview | null,
    range: "24h",
    refreshMs: 10000,
    loading: false,
    error: "" as string,
    timer: 0 as number,
    lastUpdated: null as number | null,
  }),
  actions: {
    async load(showSpinner = false) {
      if (this.loading) return;
      this.loading = true;
      if (showSpinner) this.lastUpdated = Date.now();
      try {
        this.data = await api.activity.overview(this.range);
        this.error = "";
        this.lastUpdated = Date.now();
      } catch (err: any) {
        this.error = err?.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async setRange(range: string) {
      this.range = range;
      await this.load(true);
    },
    setRefreshMs(ms: number) {
      this.refreshMs = ms;
      this.schedule();
    },
    schedule() {
      if (this.timer) {
        clearInterval(this.timer);
        this.timer = 0;
      }
      if (this.refreshMs > 0) {
        this.timer = window.setInterval(() => {
          if (!document.hidden) this.load(false);
        }, this.refreshMs);
      }
    },
    start() {
      this.load(true);
      this.schedule();
    },
    stop() {
      if (this.timer) {
        clearInterval(this.timer);
        this.timer = 0;
      }
    },
    reset() {
      this.stop();
      this.data = null;
      this.error = "";
      this.loading = false;
      this.lastUpdated = null;
    },
  },
});
