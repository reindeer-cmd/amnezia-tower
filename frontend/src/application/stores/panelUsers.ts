import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { PanelAssignment, PanelUser } from "../../domain/types";
import { useJobsStore } from "./jobs";
import { useUiStore } from "./ui";

export const usePanelUsersStore = defineStore("panelUsers", {
  state: () => ({
    users: [] as PanelUser[],
    loading: false,
    error: "",
    saving: false,
    formError: "",
  }),
  actions: {
    async load() {
      this.loading = true;
      try {
        const data = await api.users.list();
        this.users = data.users || [];
        this.error = "";
      } catch (err: any) {
        this.error = err?.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async saveUser(editingId: number | null, payload: Record<string, any>) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      this.saving = true;
      this.formError = "";
      try {
        const resp = editingId ? await api.users.update(editingId, payload) : await api.users.create(payload);
        ui.toast("User saved — syncing server accounts in background");
        if (resp.job) {
          await jobs.waitForJob(resp.job.id, 120000);
        }
        await this.load();
        return true;
      } catch (err: any) {
        this.formError = err?.message || String(err);
        return false;
      } finally {
        this.saving = false;
      }
    },
    async removeUser(user: PanelUser) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      if (!confirm(`Delete user "${user.name}" and remove their server accounts?`)) return;
      try {
        const resp = await api.users.remove(user.id);
        ui.toast("Deleting user and server accounts in background");
        if (resp.job) await jobs.waitForJob(resp.job.id, 120000);
        await this.load();
      } catch (err: any) {
        ui.toast("Delete failed: " + (err?.message || err), "err");
      }
    },
    async generateConfig(user: PanelUser, assignment: PanelAssignment) {
      const jobs = useJobsStore();
      const ui = useUiStore();
      const resp = await api.users.configJob(user.id, assignment.server_id, assignment.service);
      const done = await jobs.waitForJob(resp.job.id, 120000);
      if (done.status !== "success") throw new Error(done.error || "Config job failed");
      const result = done.result || {};
      if (result.type === "config" && result.config) {
        ui.openConfigModal(result.user || { name: user.name }, result.config, assignment.service === "xray" ? "xray" : "awg");
      }
      return result;
    },
  },
});
