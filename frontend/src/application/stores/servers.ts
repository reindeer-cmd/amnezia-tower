import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { Server } from "../../domain/types";
import { useJobsStore } from "./jobs";
import { useUiStore } from "./ui";

export const useServersStore = defineStore("servers", {
  state: () => ({
    servers: [] as Server[],
    loading: false,
    error: "",
    modalOpen: false,
    editingServer: null as Server | null,
    saving: false,
    savingLabel: "",
    formError: "",
  }),
  actions: {
    async load() {
      this.loading = true;
      try {
        const data = await api.servers.list();
        this.servers = data.servers || [];
        this.error = "";
      } catch (err: any) {
        this.error = err?.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    openServerModal(server: Server | null = null) {
      this.editingServer = server;
      this.formError = "";
      this.modalOpen = true;
    },
    closeServerModal() {
      this.modalOpen = false;
      this.editingServer = null;
      this.formError = "";
    },
    async saveServer(payload: Record<string, any>, provisionServices: string[] = []) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      this.saving = true;
      this.formError = "";
      const editingId = this.editingServer?.id || null;
      try {
        let serverId = editingId;
        if (editingId) {
          this.savingLabel = "Testing SSH and saving server…";
          const done = await jobs.submitAndWait(api.servers.update(editingId, payload), 120000);
          if (done.status !== "success") throw new Error(done.error || "Server update failed");
          const result = done.result || {};
          serverId = result.server?.id || editingId;
          ui.toast("Server updated");
        } else {
          this.savingLabel = "Testing SSH and creating server…";
          const done = await jobs.submitAndWait(api.servers.create(payload), 120000);
          if (done.status !== "success") throw new Error(done.error || "Server creation failed");
          const result = done.result || {};
          serverId = result.server?.id || result.detail?.server?.id;
          if (!serverId) throw new Error("Server was created but no id was returned");
          if (provisionServices.length) {
            this.savingLabel = "Provisioning selected services on fresh server…";
            try {
              const provDone = await jobs.submitAndWait(
                api.servers.provision(serverId, { services: provisionServices, deploy_cloudflare: false }),
                900000,
              );
              if (provDone.status !== "success") {
                ui.toast("Provisioning failed: " + (provDone.error || "unknown error"), "err");
              } else {
                const results = provDone.result?.results || {};
                const failed = Object.entries(results).filter(([, r]: any) => !r.ok && !r.skipped);
                if (failed.length) {
                  ui.toast(
                    `Provisioned with ${failed.length} issue(s): ` +
                      failed.map(([k, r]: any) => `${k}: ${r.error || r.message || ""}`).join("; ").slice(0, 260),
                    "warn",
                  );
                } else {
                  ui.toast("Fresh server provisioned");
                }
              }
            } catch (err: any) {
              ui.toast("Server saved, but provisioning failed: " + (err?.message || err), "err");
            }
          } else {
            ui.toast("Server added");
          }
        }
        await this.load();
        this.closeServerModal();
        return serverId;
      } catch (err: any) {
        this.formError = err?.message || String(err);
        throw err;
      } finally {
        this.saving = false;
        this.savingLabel = "";
      }
    },
    async probeServer(id: number) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      try {
        const done = await jobs.submitAndWait(api.servers.probe(id), 120000);
        if (done.status !== "success") throw new Error(done.error || "Probe failed");
        ui.toast("Server refreshed");
        await this.load();
      } catch (err: any) {
        ui.toast("Probe failed: " + (err?.message || err), "err");
        await this.load();
      }
    },
    async removeServer(id: number) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      const s = this.servers.find((x) => x.id === id);
      if (!confirm(`Delete server "${s ? s.name : id}" from the dashboard? This does not touch the remote server.`)) return false;
      try {
        const done = await jobs.submitAndWait(api.servers.remove(id), 60000);
        if (done.status !== "success") throw new Error(done.error || "Delete failed");
        ui.toast("Server removed");
        await this.load();
        return true;
      } catch (err: any) {
        ui.toast("Delete failed: " + (err?.message || err), "err");
        return false;
      }
    },
  },
});
