/* Dashboard frontend entrypoint (ES modules). */
import { state } from "./state.js";
import { initUsers } from "./users.js";
import { initServices } from "./services.js";
import { initServers, loadServers } from "./servers.js";
import { initWorkspace, showView, refreshWorkspace } from "./workspace.js";
import { initJobs, refreshJobs } from "./jobs.js";
import { initPanelUsers, loadPanelUsers } from "./panel-users.js";
import { initDatabase } from "./database.js";

async function onJobFinished(job) {
  try {
    if (job.target_type === "user" || job.target_type === "config") {
      if (state.view === "panel-users") await loadPanelUsers();
    }
    if (job.target_type === "server" || job.target_type === "service") {
      if (state.view === "server") await refreshWorkspace();
      if (state.view === "servers" && state.loadServers) await state.loadServers();
    }
  } catch (err) { /* ignore background refresh errors */ }
}

function init() {
  initWorkspace();
  initUsers();
  initServices();
  initServers();
  initJobs();
  initPanelUsers();
  initDatabase();
  state.onJobFinished = onJobFinished;
  loadServers();
  refreshJobs();
  showView("activity");
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
