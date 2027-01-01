import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { Job, Protocol, ServerDetail, ServerHistory, ServicesResponse } from "../../domain/types";
import { useJobsStore } from "./jobs";
import { useUiStore } from "./ui";

export interface LogState {
  loading: boolean;
  logs: string;
  error: string;
  updatedAt: number | null;
}

export const useWorkspaceStore = defineStore("workspace", {
  state: () => ({
    serverId: null as number | null,
    detail: null as ServerDetail | null,
    services: null as ServicesResponse | null,
    history: null as ServerHistory | null,
    historyRange: "24h",
    loading: false,
    error: "",
    activeTab: "dashboard",
    protocol: "awg" as Protocol,
    selectedService: "awg",
    logsByService: {} as Record<string, LogState>,
    provisionResult: null as any,
  }),
  getters: {
    server(state) {
      return state.detail?.server || null;
    },
  },
  actions: {
    async load(serverId: number, tab = "dashboard") {
      if (this.serverId !== serverId) {
        this.logsByService = {};
        this.provisionResult = null;
      }
      this.serverId = serverId;
      this.activeTab = tab || "dashboard";
      this.loading = true;
      this.error = "";
      try {
        const [detailResp, servicesResp, historyResp] = await Promise.all([
          api.servers.detail(serverId),
          api.services.list(serverId),
          api.servers.history(serverId, this.historyRange).catch(() => null),
        ]);
        this.detail = detailResp.detail;
        this.services = servicesResp;
        this.history = historyResp;
        if (!this.services?.order?.includes(this.selectedService)) {
          this.selectedService = this.services?.order?.[0] || "awg";
        }
      } catch (err: any) {
        this.error = err?.message || String(err);
        throw err;
      } finally {
        this.loading = false;
      }
    },
    async refresh() {
      if (this.serverId == null) return;
      await this.load(this.serverId, this.activeTab);
    },
    async refreshHistory(range?: string) {
      if (this.serverId == null) return;
      if (range) this.historyRange = range;
      try {
        this.history = await api.servers.history(this.serverId, this.historyRange);
      } catch {
        /* keep previous history */
      }
    },
    async updateServiceConfig(service: string, body: Record<string, any>) {
      if (this.serverId == null) return;
      const resp = await api.services.update(this.serverId, service, body);
      this.services = resp.services;
      return resp.config;
    },
    async updateServiceDefaultConfig(service: string, config: Record<string, any>) {
      if (this.serverId == null) return null;
      const resp = await api.services.updateDefaultConfig(this.serverId, service, config);
      await this.refresh();
      return resp;
    },
    async saveServicePreset(service: string, name: string, description: string, config: Record<string, any>) {
      if (this.serverId == null) return null;
      const resp = await api.services.savePreset(this.serverId, service, name, description, config);
      await this.refresh();
      return resp;
    },
    async runServiceAction(service: string, action: string): Promise<{ job?: Job; result?: any }> {
      if (this.serverId == null) return {};
      const jobs = useJobsStore();
      let promise: Promise<{ job: Job }>;
      if (service === "cloudflare" && action === "deploy-cloudflare") {
        promise = api.services.deploy(this.serverId);
      } else if (service === "cloudflare" && action === "test-cloudflare") {
        promise = api.services.test(this.serverId);
      } else {
        promise = api.services.action(this.serverId, service, action);
      }
      const done = await jobs.submitAndWait(promise, 180000);
      if (done.status !== "success") throw new Error(done.error || "Service action failed");
      if (action !== "logs") await this.refresh();
      return { job: done, result: done.result };
    },
    async provision(payload: { services: string[]; deploy_cloudflare: boolean }) {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.servers.provision(this.serverId, payload), 900000);
      if (done.status !== "success") throw new Error(done.error || "Provisioning failed");
      this.provisionResult = done.result;
      await this.refresh();
      return done.result;
    },
    async deployCloudflare() {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.services.deploy(this.serverId), 120000);
      if (done.status !== "success") throw new Error(done.error || "Worker deploy failed");
      await this.refresh();
      return done.result;
    },
    async testCloudflare() {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.services.test(this.serverId), 60000);
      if (done.status !== "success") throw new Error(done.error || "Worker test failed");
      await this.refresh();
      return done.result;
    },
    async loadLogs(service: string, silent = false) {
      if (this.serverId == null) return;
      const current = this.logsByService[service] || { loading: false, logs: "", error: "", updatedAt: null };
      this.logsByService[service] = { ...current, loading: !silent };
      try {
        const resp = await api.services.logs(this.serverId, service);
        this.logsByService[service] = {
          loading: false,
          logs: resp.logs || "(no logs)",
          error: "",
          updatedAt: Date.now(),
        };
      } catch (err: any) {
        this.logsByService[service] = {
          ...current,
          loading: false,
          error: err?.message || String(err),
        };
      }
    },
    clearLogs(service: string) {
      delete this.logsByService[service];
    },
    resetLogs() {
      this.logsByService = {};
    },
    async rawUserCreate(name: string, protocol: Protocol) {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.rawUsers.create(this.serverId, name, protocol), 180000);
      if (done.status !== "success") throw new Error(done.error || "User creation failed");
      const result = done.result || {};
      await this.refresh();
      if (result.user && result.config) {
        useUiStore().openConfigModal(result.user, result.config, protocol);
      }
      return result;
    },
    async rawUserConfig(clientId: string, protocol: Protocol) {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.rawUsers.config(this.serverId, clientId, protocol), 120000);
      if (done.status !== "success") throw new Error(done.error || "Config job failed");
      const result = done.result || {};
      if (result.user && result.config) {
        useUiStore().openConfigModal(result.user, result.config, protocol);
      }
      return result;
    },
    async rawUserReset(clientId: string, protocol: Protocol) {
      if (this.serverId == null) return null;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.rawUsers.reset(this.serverId, clientId, protocol), 180000);
      if (done.status !== "success") throw new Error(done.error || "Reset failed");
      const result = done.result || {};
      await this.refresh();
      if (result.user && result.config) {
        useUiStore().openConfigModal(result.user, result.config, protocol);
      }
      return result;
    },
    async rawUserRename(clientId: string, protocol: Protocol, name: string) {
      if (this.serverId == null) return false;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.rawUsers.rename(this.serverId, clientId, protocol, name), 120000);
      if (done.status !== "success") throw new Error(done.error || "Rename failed");
      await this.refresh();
      return true;
    },
    async rawUserDelete(clientId: string, protocol: Protocol) {
      if (this.serverId == null) return false;
      const jobs = useJobsStore();
      const done = await jobs.submitAndWait(api.rawUsers.remove(this.serverId, clientId, protocol), 120000);
      if (done.status !== "success") throw new Error(done.error || "Delete failed");
      await this.refresh();
      return true;
    },
  },
});
