import { defineStore } from "pinia";
import { api } from "../../infrastructure/api";
import type { Job, JobLog, LockTarget } from "../../domain/types";

export function jobLocks(job: Job): LockTarget[] {
  if (Array.isArray(job.locks) && job.locks.length) return job.locks;
  return [{ target_type: job.target_type, target_key: job.target_key }];
}

type FinishedListener = (job: Job) => void;

export const useJobsStore = defineStore("jobs", {
  state: () => ({
    jobs: [] as Job[],
    logsByJob: {} as Record<number, JobLog[]>,
    loading: false,
    timer: 0 as number,
    lastStatuses: new Map<number, string>(),
    notified: new Set<number>(),
    listeners: [] as FinishedListener[],
    waiters: new Map<number, Array<(job: Job) => void>>(),
  }),
  getters: {
    activeJobs(state): Job[] {
      return state.jobs.filter((j) => j.status === "queued" || j.status === "running");
    },
    activeCount(): number {
      return this.activeJobs.length;
    },
  },
  actions: {
    onFinished(listener: FinishedListener): () => void {
      this.listeners.push(listener);
      return () => {
        this.listeners = this.listeners.filter((l) => l !== listener);
      };
    },
    _notifyFinished(job: Job) {
      if (this.notified.has(job.id)) return;
      this.notified.add(job.id);
      for (const listener of this.listeners) {
        try {
          listener(job);
        } catch {
          /* ignore listener errors */
        }
      }
      const waiters = this.waiters.get(job.id) || [];
      this.waiters.delete(job.id);
      waiters.forEach((resolve) => resolve(job));
    },
    activeJobFor(targetType: string, targetKey?: string | number | null): Job | null {
      const key = targetKey == null ? null : String(targetKey);
      return (
        this.activeJobs.find((job) =>
          jobLocks(job).some(
            (lock) => lock.target_type === targetType && (key === null || String(lock.target_key) === key),
          ),
        ) || null
      );
    },
    isLocked(targetType: string, targetKey?: string | number | null): boolean {
      return !!this.activeJobFor(targetType, targetKey);
    },
    async refresh() {
      if (this.loading) return;
      this.loading = true;
      try {
        const data = await api.jobs.list(40);
        const jobs = data.jobs || [];
        for (const job of jobs) {
          const prev = this.lastStatuses.get(job.id);
          if (
            prev &&
            prev !== job.status &&
            (job.status === "success" || job.status === "failed")
          ) {
            this._notifyFinished(job);
          }
          this.lastStatuses.set(job.id, job.status);
        }
        this.jobs = jobs;
      } catch {
        /* keep last known jobs */
      } finally {
        this.loading = false;
      }
    },
    startPolling() {
      if (this.timer) return;
      this.refresh();
      this.timer = window.setInterval(() => this.refresh(), 1200);
    },
    stopPolling() {
      if (this.timer) {
        clearInterval(this.timer);
        this.timer = 0;
      }
    },
    async loadLogs(jobId: number, _silent = false): Promise<JobLog[]> {
      try {
        const data = await api.jobs.logs(jobId);
        const logs = data.logs || [];
        const previous = this.logsByJob[jobId] || [];
        if (logs.length >= previous.length) {
          this.logsByJob = { ...this.logsByJob, [jobId]: logs };
        }
        return logs;
      } catch {
        return this.logsByJob[jobId] || [];
      }
    },
    async waitForJob(
      jobId: number,
      timeoutMs = 120000,
      onUpdate?: (job: Job) => void,
    ): Promise<Job> {
      const start = Date.now();
      while (Date.now() - start < timeoutMs) {
        const data = await api.jobs.get(jobId);
        const job = data.job;
        const idx = this.jobs.findIndex((j) => j.id === job.id);
        if (idx >= 0) this.jobs[idx] = { ...this.jobs[idx], ...job };
        else this.jobs.unshift(job);
        try {
          onUpdate?.(job);
        } catch {
          /* ignore progress callbacks */
        }
        if (job.status === "success" || job.status === "failed") {
          this.lastStatuses.set(job.id, job.status);
          this._notifyFinished(job);
          await this.refresh();
          return job;
        }
        await new Promise((resolve) => setTimeout(resolve, 450));
      }
      throw new Error(`Timed out waiting for job #${jobId}`);
    },
    async submitAndWait(
      jobPromise: Promise<{ job: Job }>,
      timeoutMs = 120000,
      onUpdate?: (job: Job) => void,
    ): Promise<Job> {
      const resp = await jobPromise;
      const job = resp.job;
      if (job) {
        this.jobs = [job, ...this.jobs.filter((j) => j.id !== job.id)];
        this.lastStatuses.set(job.id, job.status);
        try {
          onUpdate?.(job);
        } catch {
          /* ignore progress callbacks */
        }
      }
      await this.refresh();
      return this.waitForJob(job.id, timeoutMs, onUpdate);
    },
  },
});
