/* Background jobs: polling, progress tray, modal history and target locks. */
import { api, esc, showToast } from "./api.js";
import { state, $ } from "./state.js";

const STATUS_CLASS = { queued: "warn", running: "online", success: "online", failed: "offline" };
let pollTimer = null;
let lastStatuses = new Map();
let initialized = false;

export function activateJobs() {
  return (state.jobs || []).filter((j) => j.status === "queued" || j.status === "running");
}

function jobLocks(job) {
  if (Array.isArray(job.locks) && job.locks.length) return job.locks;
  return [{ target_type: job.target_type, target_key: job.target_key }];
}

export function activeJobFor(targetType, targetKey) {
  const key = targetKey == null ? null : String(targetKey);
  return (state.jobs || []).find((j) =>
    (j.status === "queued" || j.status === "running") &&
    jobLocks(j).some((lock) =>
      lock.target_type === targetType &&
      (key === null || String(lock.target_key) === key)
    )
  ) || null;
}

export function isLocked(targetType, targetKey) {
  return !!activeJobFor(targetType, targetKey);
}

function progressBar(job) {
  const pct = Math.max(0, Math.min(100, Number(job.progress) || 0));
  return '<div class="job-progress"><div class="job-progress-fill" style="width:' + pct + '%"></div></div>';
}

function jobRow(job, compact) {
  const active = job.status === "queued" || job.status === "running";
  const cls = STATUS_CLASS[job.status] || "offline";
  const label = job.status === "queued" ? "Queued" : job.status === "running" ? "Working" :
    job.status === "success" ? "Done" : "Failed";
  return '<div class="job-row' + (active ? " is-active" : "") + '">' +
    '<div class="job-top"><span class="badge ' + cls + '">' + esc(label) + "</span>" +
    '<b>' + esc(job.action || job.kind) + '</b><span class="job-target mono">' + esc(job.target_type) + ":" + esc(job.target_key) + "</span>" +
    '<span class="job-pct">' + (active ? esc(String(job.progress || 0)) + "%" : "") + "</span></div>" +
    progressBar(job) +
    '<div class="job-msg">' + esc(job.message || job.error || "") + "</div>" +
    (job.error ? '<div class="server-error">' + esc(job.error) + "</div>" : "") +
    (compact ? "" : "") +
    "</div>";
}

function renderJobs() {
  const jobs = state.jobs || [];
  const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
  const count = $("jobs-count");
  if (count) count.textContent = String(active.length);
  const tray = $("jobs-tray");
  if (tray) {
    if (!active.length) {
      tray.classList.add("hidden");
      tray.innerHTML = "";
    } else {
      tray.classList.remove("hidden");
      tray.innerHTML = '<div class="jobs-tray-head">Background jobs <span class="badge online">' + active.length + " active</span></div>" +
        active.map((j) => jobRow(j, true)).join("");
    }
  }
  const list = $("jobs-list");
  if (list) {
    list.innerHTML = jobs.length ? jobs.map((j) => jobRow(j)).join("") : '<div class="empty">No jobs yet</div>';
  }
}

export async function refreshJobs() {
  try {
    const data = await api("/api/jobs?limit=40");
    const jobs = data.jobs || [];
    const finished = [];
    for (const job of jobs) {
      const prev = lastStatuses.get(job.id);
      if (prev && prev !== job.status && (job.status === "success" || job.status === "failed")) {
        finished.push(job);
      }
      lastStatuses.set(job.id, job.status);
    }
    state.jobs = jobs;
    renderJobs();
    if (state.onJobsPoll) {
      try { state.onJobsPoll(); } catch (e) { /* ignore */ }
    }
    for (const job of finished) {
      if (job.status === "success") showToast("Job done: " + (job.action || job.kind) + " (" + job.target_type + " " + job.target_key + ")");
      else showToast("Job failed: " + (job.error || job.message || job.action), "err");
      if (state.onJobFinished) {
        try { await state.onJobFinished(job); } catch (e) { /* ignore */ }
      }
    }
  } catch (err) {
    // keep the last known jobs; don't spam toasts
  }
}

export async function waitForJob(jobId, timeoutMs) {
  const start = Date.now();
  while (Date.now() - start < (timeoutMs || 120000)) {
    const data = await api("/api/jobs/" + jobId);
    const job = data.job;
    if (job.status === "success" || job.status === "failed") return job;
    await new Promise((r) => setTimeout(r, 700));
  }
  throw new Error("Timed out waiting for job");
}

export function initJobs() {
  if (initialized) return;
  initialized = true;
  state.jobs = [];
  state.activeJobFor = activeJobFor;
  state.isLocked = isLocked;
  const toggle = $("jobs-toggle");
  if (toggle) toggle.addEventListener("click", () => $("jobs-modal").classList.remove("hidden"));
  pollTimer = setInterval(refreshJobs, 1200);
  refreshJobs();
}
