<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import { formatLogTime } from "../../domain/format";
import type { Job, JobLog } from "../../domain/types";
import AppIcon from "./AppIcon.vue";
import BaseModal from "./BaseModal.vue";

const jobs = useJobsStore();
const ui = useUiStore();
const active = computed(() => jobs.activeJobs);
const expandedJob = ref<number | null>(null);
let logTimer = 0;

function statusLabel(status: Job["status"]) {
  return status === "queued" ? "Queued" : status === "running" ? "Working" : status === "success" ? "Done" : "Failed";
}
function statusClass(status: Job["status"]) {
  return status === "queued" ? "warn" : status === "running" ? "info" : status === "success" ? "online" : "offline";
}
function progress(job: Job) {
  return Math.max(0, Math.min(100, Number(job.progress) || 0));
}
function logsFor(jobId: number): JobLog[] {
  return jobs.logsByJob[jobId] || [];
}
function toggleLog(job: Job) {
  expandedJob.value = expandedJob.value === job.id ? null : job.id;
  if (expandedJob.value) void jobs.loadLogs(job.id);
}
function stopLogTimer() {
  if (logTimer) {
    clearInterval(logTimer);
    logTimer = 0;
  }
}

watch(
  () => [
    ui.jobsModalOpen,
    expandedJob.value,
    jobs.jobs.find((job) => job.id === expandedJob.value)?.status,
  ],
  ([open, id, status]) => {
    stopLogTimer();
    const jobId = Number(id);
    if (!open || !jobId) return;
    void jobs.loadLogs(jobId);
    if (status === "queued" || status === "running") {
      logTimer = window.setInterval(() => {
        void jobs.loadLogs(jobId, true);
      }, 1000);
    }
  },
);

onBeforeUnmount(stopLogTimer);
</script>

<template>
  <div v-if="active.length" class="jobs-tray" @click="ui.jobsModalOpen = true">
    <div class="jobs-tray-head">
      <span>Background jobs</span>
      <span class="badge info">{{ active.length }} active</span>
    </div>
    <div v-for="job in active.slice(0, 4)" :key="job.id" class="job-mini">
      <div class="job-mini-top">
        <b>{{ job.action }}</b>
        <span class="job-pct">{{ progress(job) }}%</span>
      </div>
      <div class="job-progress small"><div class="job-progress-fill" :style="{ width: progress(job) + '%' }"></div></div>
      <div class="job-msg">{{ job.message || job.error || "" }}</div>
    </div>
    <div v-if="active.length > 4" class="jobs-tray-more">+{{ active.length - 4 }} more</div>
  </div>

  <BaseModal :open="ui.jobsModalOpen" title="Background jobs" wide @close="ui.jobsModalOpen = false">
    <div class="jobs-list">
      <div v-if="!jobs.jobs.length" class="empty">No jobs yet</div>
      <div v-for="job in jobs.jobs" :key="job.id" class="job-row" :class="{ 'is-active': job.status === 'queued' || job.status === 'running' }">
        <div class="job-top">
          <span class="badge" :class="statusClass(job.status)">{{ statusLabel(job.status) }}</span>
          <b>{{ job.action || job.kind }}</b>
          <span class="job-target mono">{{ job.target_type }}:{{ job.target_key }}</span>
          <span class="job-pct">{{ job.status === "queued" || job.status === "running" ? progress(job) + "%" : "" }}</span>
        </div>
        <div class="job-progress">
          <div class="job-progress-fill" :style="{ width: progress(job) + '%' }"></div>
        </div>
        <div class="job-msg">{{ job.message || job.error || "" }}</div>
        <div v-if="job.error" class="server-error">{{ job.error }}</div>
        <div class="job-footer">
          <div v-if="job.locks && job.locks.length" class="job-locks">
            <span v-for="lock in job.locks" :key="lock.target_type + ':' + lock.target_key" class="lock-chip">
              <AppIcon name="lock" :size="12" /> {{ lock.target_type }}:{{ lock.target_key }}
            </span>
          </div>
          <button
            type="button"
            class="ghost-btn small job-log-toggle"
            :class="{ 'is-active': expandedJob === job.id }"
            :aria-expanded="expandedJob === job.id"
            @click="toggleLog(job)"
          >
            <AppIcon name="terminal" :size="12" />
            {{ expandedJob === job.id ? "Hide log" : "Log" }}
            <span v-if="logsFor(job.id).length" class="pill-count">{{ logsFor(job.id).length }}</span>
          </button>
        </div>
        <div v-if="expandedJob === job.id" class="job-log-panel">
          <div v-if="!logsFor(job.id).length" class="hint">No log entries yet.</div>
          <ol v-else class="job-log-list">
            <li v-for="entry in logsFor(job.id)" :key="entry.id" class="job-log-line" :class="`level-${entry.level}`">
              <span class="job-log-time">{{ formatLogTime(entry.ts) }}</span>
              <span v-if="entry.progress != null" class="job-log-progress">{{ entry.progress }}%</span>
              <span class="job-log-msg">{{ entry.message }}</span>
            </li>
          </ol>
        </div>
      </div>
    </div>
  </BaseModal>
</template>
