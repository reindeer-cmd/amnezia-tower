/* Tower SQLite database export/import and schema info. */
import { api, esc, showToast } from "./api.js";
import { state, $ } from "./state.js";
import { refreshJobs, waitForJob, activeJobFor } from "./jobs.js";

function renderDatabase() {
  const wrap = $("database-card");
  if (!wrap) return;
  const db = state.database || {};
  const version = db.schema_version != null ? db.schema_version : "?";
  const current = db.current_schema_version != null ? db.current_schema_version : "?";
  const locked = activeJobFor("database", "tower");
  const dis = locked ? " disabled" : "";
  wrap.innerHTML =
    '<header class="card-head"><div><h3>Tower database</h3>' +
    '<p>Backup, move or restore the Amnezia Tower SQLite database</p></div>' +
    '<span class="badge ' + (db.app_id === "amnezia-tower" ? "online" : "warn") + '">' +
    esc(db.app_id || "amnezia-tower") + " · schema v" + esc(version) + "</span></header>" +
    '<div class="database-grid">' +
    '<div><span class="k">Database file</span><b class="mono">' + esc(db.filename || "activity.db") + '</b></div>' +
    '<div><span class="k">Schema version</span><b>v' + esc(version) + " / panel v" + esc(current) + "</b></div>" +
    '<div><span class="k">Compatibility</span><b>' + (db.compatible ? "Current" : "Needs newer panel") + "</b></div>" +
    "</div>" +
    '<div class="settings-actions">' +
    '<button type="button" class="primary-btn small" id="db-export-btn"' + dis + ">Export DB</button>" +
    '<button type="button" class="ghost-btn small" id="db-import-btn"' + dis + ">Import DB</button>" +
    '<input type="file" id="db-import-input" accept=".db,.sqlite,.sqlite3,application/octet-stream" class="hidden">' +
    "</div>" +
    '<div class="hint">Export downloads a consistent SQLite snapshot of this tower database. Import accepts only an ' +
    "Amnezia Tower database (app marker <code>amnezia-tower</code>) whose schema version is not lower than v" +
    esc(current) + ". The current database is only replaced after validation.</div>";
  $("db-export-btn")?.addEventListener("click", exportDatabase);
  $("db-import-btn")?.addEventListener("click", () => $("db-import-input")?.click());
  $("db-import-input")?.addEventListener("change", importDatabase);
}

export async function loadDatabaseInfo() {
  try {
    const data = await api("/api/db");
    state.database = data.database || {};
  } catch (err) {
    state.database = { app_id: "amnezia-tower", schema_version: null, current_schema_version: null, compatible: false };
  }
  renderDatabase();
}

async function exportDatabase() {
  const btn = $("db-export-btn");
  if (btn) btn.disabled = true;
  try {
    const resp = await fetch("/api/db/export");
    if (!resp.ok) {
      let msg = "HTTP " + resp.status;
      try { const j = await resp.json(); msg = j.error || msg; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    const blob = await resp.blob();
    const disp = resp.headers.get("Content-Disposition") || "";
    const m = /filename="?([^";]+)"?/i.exec(disp);
    const filename = m ? m[1] : "amnezia-tower.db";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    showToast("Tower database exported");
  } catch (err) {
    showToast("Export failed: " + err.message, "err");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function importDatabase(event) {
  const input = event.target;
  const file = input.files && input.files[0];
  if (!file) return;
  const current = (state.database && state.database.current_schema_version) || "current";
  if (!confirm('Import "' + file.name + '"? This replaces the current tower database. It must be an Amnezia Tower DB with schema version v' + current + " or newer.")) {
    input.value = "";
    return;
  }
  const btn = $("db-import-btn");
  if (btn) btn.disabled = true;
  try {
    const buf = await file.arrayBuffer();
    const resp = await fetch("/api/db/import", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: buf,
    });
    let data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok) throw new Error((data && data.error) || ("HTTP " + resp.status));
    const job = data.job;
    if (!job) throw new Error("No background job returned");
    showToast("Database import started");
    await refreshJobs();
    const done = await waitForJob(job.id, 120000);
    await refreshJobs();
    if (done.status !== "success") throw new Error(done.error || "Import failed");
    const res = done.result || {};
    showToast("Database imported (schema v" + (res.schema_version || current) + "). Reloading…");
    setTimeout(() => window.location.reload(), 700);
  } catch (err) {
    showToast("Import failed: " + err.message, "err");
    if (btn) btn.disabled = false;
    input.value = "";
  }
}

export function initDatabase() {
  state.loadDatabaseInfo = loadDatabaseInfo;
}
