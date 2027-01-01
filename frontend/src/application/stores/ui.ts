import { defineStore } from "pinia";

export type ToastKind = "ok" | "warn" | "err";
export interface ToastItem {
  id: number;
  message: string;
  kind: ToastKind;
}

export interface ConfigModalState {
  user: Record<string, any>;
  config: Record<string, any>;
  protocol: "awg" | "xray";
}

let toastId = 0;

export const useUiStore = defineStore("ui", {
  state: () => ({
    theme: "dark" as "dark" | "light",
    toasts: [] as ToastItem[],
    configModal: null as ConfigModalState | null,
    jobsModalOpen: false,
    sidebarOpen: false,
  }),
  actions: {
    initTheme() {
      const saved = localStorage.getItem("tower-theme");
      const prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
      this.theme = saved === "light" || saved === "dark" ? (saved as "light" | "dark") : (prefersLight ? "light" : "dark");
      this.applyTheme();
    },
    applyTheme() {
      document.documentElement.dataset.theme = this.theme;
      document.documentElement.classList.toggle("dark", this.theme === "dark");
      document.documentElement.style.colorScheme = this.theme;
    },
    toggleTheme() {
      this.theme = this.theme === "dark" ? "light" : "dark";
      localStorage.setItem("tower-theme", this.theme);
      this.applyTheme();
    },
    toast(message: string, kind: ToastKind = "ok", timeout = 4200) {
      const id = ++toastId;
      this.toasts.push({ id, message, kind });
      window.setTimeout(() => this.dismissToast(id), timeout);
    },
    dismissToast(id: number) {
      this.toasts = this.toasts.filter((t) => t.id !== id);
    },
    openConfigModal(user: Record<string, any>, config: Record<string, any>, protocol: "awg" | "xray") {
      this.configModal = { user, config, protocol };
    },
    closeConfigModal() {
      this.configModal = null;
    },
    toggleSidebar(open?: boolean) {
      this.sidebarOpen = open === undefined ? !this.sidebarOpen : open;
    },
  },
});
