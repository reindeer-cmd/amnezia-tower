import type { ConfigPreset, Job, JobLog, Protocol } from "../domain/types";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface RequestOptions {
  method?: string;
  body?: any;
  headers?: Record<string, string>;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  let body: BodyInit | undefined;
  if (options.body !== undefined && options.body !== null) {
    if (typeof options.body === "string" || options.body instanceof FormData || options.body instanceof Blob || options.body instanceof ArrayBuffer || ArrayBuffer.isView(options.body)) {
      body = options.body as BodyInit;
    } else {
      if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      body = JSON.stringify(options.body);
    }
  } else if (options.body === "") {
    body = "";
  }
  const resp = await fetch(path, { method: options.method, headers, body });
  let data: any = null;
  const contentType = resp.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
  } else if (!resp.ok) {
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
  }
  if (!resp.ok) {
    const message = data && data.error ? String(data.error) : `HTTP ${resp.status}`;
    throw new ApiError(message, resp.status);
  }
  return data as T;
}

export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const resp = await fetch(path);
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const j = await resp.json();
      if (j && j.error) msg = String(j.error);
    } catch {
      /* ignore */
    }
    throw new ApiError(msg, resp.status);
  }
  const blob = await resp.blob();
  const disp = resp.headers.get("content-disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(disp);
  const filename = match ? match[1] : fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function downloadText(filename: string, text: string, mime = "text/plain;charset=utf-8"): void {
  const blob = new Blob([text || ""], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function copyText(text: string, label = "Value"): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

export const api = {
  activity: {
    overview: (range: string) => request<any>(`/api/overview?range=${encodeURIComponent(range)}`),
  },
  servers: {
    list: () => request<{ servers: any[] }>("/api/servers"),
    create: (body: Record<string, any>) => request<{ job: Job }>("/api/servers", { method: "POST", body }),
    update: (id: number, body: Record<string, any>) => request<{ job: Job }>(`/api/servers/${id}`, { method: "PATCH", body }),
    remove: (id: number) => request<{ job: Job }>(`/api/servers/${id}`, { method: "DELETE" }),
    detail: (id: number) => request<{ detail: any }>(`/api/servers/${id}`),
    probe: (id: number) => request<{ job: Job }>(`/api/servers/${id}/probe`, { method: "POST", body: {} }),
    history: (id: number, range = "24h") => request<any>(`/api/servers/${id}/history?range=${encodeURIComponent(range)}`),
    provision: (id: number, body: { services?: string[]; deploy_cloudflare?: boolean }) =>
      request<{ job: Job }>(`/api/servers/${id}/provision`, { method: "POST", body }),
  },
  rawUsers: {
    list: (serverId: number, protocol: Protocol) =>
      request<{ protocol: Protocol; users: any[] }>(`/api/servers/${serverId}/users?protocol=${protocol}`),
    create: (serverId: number, name: string, protocol: Protocol) =>
      request<{ job: Job }>(`/api/servers/${serverId}/users`, { method: "POST", body: { name, protocol } }),
    config: (serverId: number, clientId: string, protocol: Protocol) =>
      request<{ job: Job }>(`/api/servers/${serverId}/users/config`, { method: "POST", body: { client_id: clientId, protocol } }),
    reset: (serverId: number, clientId: string, protocol: Protocol) =>
      request<{ job: Job }>(`/api/servers/${serverId}/users/reset`, { method: "POST", body: { client_id: clientId, protocol } }),
    rename: (serverId: number, clientId: string, protocol: Protocol, name: string) =>
      request<{ job: Job }>(`/api/servers/${serverId}/users/rename`, { method: "POST", body: { client_id: clientId, protocol, name } }),
    remove: (serverId: number, clientId: string, protocol: Protocol) =>
      request<{ job: Job }>(`/api/servers/${serverId}/users/delete`, { method: "POST", body: { client_id: clientId, protocol } }),
  },
  services: {
    list: (serverId: number) => request<any>(`/api/servers/${serverId}/services`),
    get: (serverId: number, service: string) => request<any>(`/api/servers/${serverId}/services/${service}`),
    update: (serverId: number, service: string, body: Record<string, any>) =>
      request<any>(`/api/servers/${serverId}/services/${service}`, { method: "PATCH", body }),
    updateDefaultConfig: (serverId: number, service: string, config: Record<string, any>) =>
      request<any>(`/api/servers/${serverId}/services/${service}/config/default`, { method: "POST", body: { config } }),
    savePreset: (serverId: number, service: string, name: string, description: string, config: Record<string, any>) =>
      request<any>(`/api/servers/${serverId}/services/${service}/config/save-preset`, { method: "POST", body: { name, description, config } }),
    action: (serverId: number, service: string, action: string) =>
      request<{ job: Job }>(`/api/servers/${serverId}/services/${service}/${action}`, { method: "POST", body: {} }),
    deploy: (serverId: number) =>
      request<{ job: Job }>(`/api/servers/${serverId}/services/cloudflare/deploy`, { method: "POST", body: {} }),
    test: (serverId: number) =>
      request<{ job: Job }>(`/api/servers/${serverId}/services/cloudflare/test`, { method: "POST", body: {} }),
    logs: (serverId: number, service: string) =>
      request<{ ok: boolean; service: string; container: string; logs: string }>(
        `/api/servers/${serverId}/services/${service}/logs`,
      ),
  },
  users: {
    list: () => request<{ users: any[] }>("/api/users"),
    get: (id: number) => request<{ user: any }>(`/api/users/${id}`),
    create: (body: Record<string, any>) => request<{ user: any; job: Job }>("/api/users", { method: "POST", body }),
    update: (id: number, body: Record<string, any>) =>
      request<{ user: any; job: Job }>(`/api/users/${id}`, { method: "PATCH", body }),
    remove: (id: number) => request<{ job: Job }>(`/api/users/${id}`, { method: "DELETE" }),
    configJob: (id: number, serverId: number, service: string) =>
      request<{ job: Job }>(`/api/users/${id}/config`, { method: "POST", body: { server_id: serverId, service } }),
  },
  configPresets: {
    list: (service?: string) =>
      request<{ presets: ConfigPreset[] }>(`/api/config-presets${service ? `?service=${encodeURIComponent(service)}` : ""}`),
    create: (body: { service: string; name: string; description?: string; config: Record<string, any>; is_default?: boolean }) =>
      request<{ preset: ConfigPreset }>("/api/config-presets", { method: "POST", body }),
    update: (id: number, body: { name?: string; description?: string; config?: Record<string, any>; is_default?: boolean }) =>
      request<{ preset: ConfigPreset }>(`/api/config-presets/${id}`, { method: "PATCH", body }),
    remove: (id: number) => request<{ ok: boolean }>(`/api/config-presets/${id}`, { method: "DELETE" }),
    setDefault: (id: number) => request<{ preset: ConfigPreset }>(`/api/config-presets/${id}/default`, { method: "POST", body: {} }),
  },
  jobs: {
    list: (limit = 40) => request<{ jobs: Job[] }>(`/api/jobs?limit=${limit}`),
    get: (id: number) => request<{ job: Job }>(`/api/jobs/${id}`),
    logs: (id: number) => request<{ logs: JobLog[] }>(`/api/jobs/${id}/logs`),
  },
  database: {
    info: () => request<{ database: any }>("/api/db"),
    export: () => downloadFile("/api/db/export", "amnezia-tower.db"),
    importFile: (file: File) =>
      request<{ job: Job }>("/api/db/import", {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      }),
  },
};
