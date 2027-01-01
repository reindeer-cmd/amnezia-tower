import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { Overview, ServerHistory } from "../../domain/types";

export const useActivityStore = defineStore("activity", {
  state: () => ({
    data: null as Overview | null,
    range: "24h",
    refreshMs: 10000,
    loading: false,
    error: "" as string,
    timer: 0 as number,
    lastUpdated: null as number | null,
    serverHistories: {} as Record<number, ServerHistory>,
    serverHistoryLoading: false,
    serverHistoryError: "",
    historyRequestId: 0,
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
    async loadServerHistories(ids: number[], range?: string) {
      const targetRange = range || this.range;
      if (!ids.length) {
        this.serverHistories = {};
        this.serverHistoryError = "";
        this.serverHistoryLoading = false;
        return;
      }
      const requestId = ++this.historyRequestId;
      this.serverHistoryLoading = true;
      try {
        const results = await Promise.all(
          ids.map(async (id) => {
            try {
              return { id, history: await api.servers.history(id, targetRange), error: "" };
            } catch (err: any) {
              return { id, history: null, error: err?.message || String(err) };
            }
          }),
        );
        if (requestId !== this.historyRequestId) return;
        const validIds = new Set(ids);
        const next: Record<number, ServerHistory> = {};
        for (const [key, value] of Object.entries(this.serverHistories)) {
          if (validIds.has(Number(key))) next[Number(key)] = value;
        }
        const errors: string[] = [];
        for (const result of results) {
          if (result.history) next[result.id] = result.history;
          else if (result.error) errors.push(`#${result.id}: ${result.error}`);
        }
        this.serverHistories = next;
        this.serverHistoryError = errors.join(" · ");
      } finally {
        if (requestId === this.historyRequestId) this.serverHistoryLoading = false;
      }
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
      this.serverHistories = {};
      this.serverHistoryError = "";
      this.serverHistoryLoading = false;
      this.historyRequestId += 1;
    },
  },
});
