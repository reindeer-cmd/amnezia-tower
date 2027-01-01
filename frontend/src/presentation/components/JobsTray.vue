<script setup lang="ts">
import { computed } from "vue";
import { useJobsStore } from "../../application/stores/jobs";
import { useUiStore } from "../../application/stores/ui";
import type { Job } from "../../domain/types";
import AppIcon from "./AppIcon.vue";
import BaseModal from "./BaseModal.vue";

const jobs = useJobsStore();
const ui = useUiStore();
const active = computed(() => jobs.activeJobs);

function statusLabel(status: Job["status"]) {
  return status === "queued" ? "Queued" : status === "running" ? "Working" : status === "success" ? "Done" : "Failed";
}
function statusClass(status: Job["status"]) {
  return status === "queued" ? "warn" : status === "running" ? "info" : status === "success" ? "online" : "offline";
}
function progress(job: Job) {
  return Math.max(0, Math.min(100, Number(job.progress) || 0));
}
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
        <div v-if="job.locks && job.locks.length" class="job-locks">
          <span v-for="lock in job.locks" :key="lock.target_type + ':' + lock.target_key" class="lock-chip">
            <AppIcon name="lock" :size="12" /> {{ lock.target_type }}:{{ lock.target_key }}
          </span>
        </div>
      </div>
    </div>
  </BaseModal>
</template>
