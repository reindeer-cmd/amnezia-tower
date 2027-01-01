import { createRouter, createWebHistory } from "vue-router";
import ActivityView from "./presentation/views/ActivityView.vue";
import ConfigsView from "./presentation/views/ConfigsView.vue";
import PanelUsersView from "./presentation/views/PanelUsersView.vue";
import ServerWorkspaceView from "./presentation/views/ServerWorkspaceView.vue";
import ServersView from "./presentation/views/ServersView.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", redirect: "/activity" },
    {
      path: "/activity",
      name: "activity",
      component: ActivityView,
      meta: { title: "VPN activity", desc: "Live tunnel telemetry, peers, traffic and connection events" },
    },
    {
      path: "/servers",
      name: "servers",
      component: ServersView,
      meta: { title: "Servers", desc: "Manage remote Amnezia nodes over SSH and back up the tower database" },
    },
    {
      path: "/configs",
      name: "configs",
      component: ConfigsView,
      meta: { title: "Configs", desc: "Global service config presets, defaults and descriptions" },
    },
    {
      path: "/users",
      name: "panel-users",
      component: PanelUsersView,
      meta: { title: "Access & quotas", desc: "Unified users, expiry, traffic limits and assigned VPN services" },
    },
    {
      path: "/servers/:id/:tab?",
      name: "server-workspace",
      component: ServerWorkspaceView,
      meta: { workspace: true },
    },
    { path: "/:pathMatch(.*)*", redirect: "/activity" },
  ],
});
