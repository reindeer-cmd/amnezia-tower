export type Protocol = "awg" | "xray";
export type ServiceId = "awg" | "xray" | "cloudflare" | "dns" | "telegram_mt" | "telegram_web";
export type PanelServiceId = "awg" | "xray" | "telegram_mt" | "telegram_web";
export type JobStatus = "queued" | "running" | "success" | "failed";
export type JobLogLevel = "info" | "success" | "warn" | "error";

export interface LockTarget {
  target_type: string;
  target_key: string;
}

export interface JobLog {
  id: number;
  job_id: number;
  ts: number;
  level: JobLogLevel;
  progress?: number | null;
  message: string;
}

export interface Job {
  id: number;
  kind: string;
  target_type: string;
  target_key: string;
  target: string;
  action: string;
  status: JobStatus;
  progress: number;
  message: string;
  error?: string | null;
  created_at: number;
  started_at?: number | null;
  finished_at?: number | null;
  has_result?: boolean;
  result?: any;
  locks?: LockTarget[];
}

export interface Server {
  id: number;
  name: string;
  ssh_host: string;
  ssh_port: number;
  ssh_user: string;
  ssh_auth?: "password" | "key";
  has_password?: boolean;
  container: string;
  client_endpoint_host?: string | null;
  client_endpoint_port?: number | null;
  client_dns: string;
  xray_container: string;
  xray_client_endpoint_host?: string | null;
  xray_client_endpoint_port?: number | null;
  detected_port?: number | null;
  server_public_key?: string | null;
  subnet?: string | null;
  last_status: string;
  last_error?: string | null;
  last_probe?: number | null;
  tracker_reachable?: number;
  last_seen?: number | null;
  tracker_error?: string | null;
  created_at?: number;
  updated_at?: number;
}

export interface RawUser {
  clientId: string;
  name?: string;
  allowed_ip?: string;
  allowed_ips?: string;
  creationDate?: string;
  has_config?: boolean;
  flow?: string;
}

export interface XrayState {
  ok?: boolean;
  status?: string;
  error?: string | null;
  container?: string;
  container_exists?: boolean;
  users?: RawUser[];
  port?: number | null;
  endpoint_host?: string;
  endpoint_port?: number | null;
  server_public_key?: string;
  short_id?: string;
  sni?: string;
  flow?: string;
  security?: string;
  fingerprint?: string;
  network?: string;
  transport?: string;
  alpn?: string;
  tls_fingerprint?: string;
  xhttp_mode?: string;
  xhttp_host?: string;
  xhttp_path?: string;
  xhttp_disable_grpc?: boolean;
  xhttp_disable_sse?: boolean;
  mkcp_tti?: string;
  mkcp_mtu?: string;
  mkcp_uplink_capacity?: string;
  mkcp_downlink_capacity?: string;
  mkcp_cwnd_multiplier?: string;
  mkcp_max_sending_window?: string;
}

export interface ServerDetail {
  server?: Server;
  status?: string;
  error?: string | null;
  container_exists?: boolean;
  container?: string;
  listen_port?: number | null;
  server_public_key?: string | null;
  subnet_address?: string;
  subnet_cidr?: number;
  interface_public?: Record<string, string>;
  users?: RawUser[];
  xray?: XrayState;
  docker_installed?: boolean;
  docker_version?: string;
  [key: string]: any;
}

export interface ConfigPreset {
  id: number;
  service: string;
  name: string;
  description: string;
  config: Record<string, any>;
  is_default: boolean;
  created_at: number;
  updated_at: number;
}

export interface ServiceStatus {
  id: string;
  config_mode?: "default" | "preset" | "custom";
  preset_id?: number | null;
  preset_name?: string;
  default_preset_name?: string;
  label: string;
  description: string;
  container?: string;
  exists?: boolean;
  running?: boolean;
  health?: string;
  status?: string;
  ports?: string;
  config?: Record<string, any>;
  links?: Record<string, string>;
  enabled?: boolean;
  worker_host?: string;
  [key: string]: any;
}

export interface ServicesResponse {
  server_id: number;
  docker: boolean;
  docker_version: string;
  containers: Record<string, { name: string; status: string; ports?: string }>;
  services: Record<string, ServiceStatus>;
  order: string[];
}

export interface PanelAssignment {
  server_id: number;
  server_name?: string;
  service: string;
  label?: string;
  active?: boolean;
  status?: string;
  blocked_reason?: string | null;
  client_id?: string;
}

export interface PanelUser {
  id: number;
  name: string;
  note: string;
  enabled: boolean;
  expires_at?: number | null;
  expired?: boolean;
  data_limit_bytes: number;
  data_limit_gb: number;
  used_bytes: number;
  used_gb: number;
  speed_limit_kbps: number;
  speed_limit_mbps: number;
  status: string;
  blocked_reason?: string | null;
  assignments: PanelAssignment[];
  active_job?: Job | null;
  config_jobs?: Job[];
  created_at: number;
  updated_at: number;
}

export interface DatabaseInfo {
  app_id: string;
  schema_version: number;
  current_schema_version: number;
  compatible: boolean;
  filename?: string;
  backend?: string;
  location?: string;
}

export interface ServerHistoryPoint {
  ts: number;
  reachable: number;
  latency_ms?: number | null;
  uptime_s?: number | null;
  load1?: number | null;
  mem_used?: number | null;
  mem_total?: number | null;
  disk_used?: number | null;
  disk_total?: number | null;
  net_rx?: number | null;
  net_tx?: number | null;
  awg_peers?: number;
  awg_online?: number;
  awg_rx?: number;
  awg_tx?: number;
  xray_clients?: number;
  docker_running?: number;
  docker_total?: number;
}

export interface ServerHistory {
  server_id: number;
  server_name: string;
  range: string;
  now: number;
  sample_count: number;
  step_seconds: number;
  latest?: Record<string, any> | null;
  series: ServerHistoryPoint[];
}

export interface ActivityPeer {
  id: string;
  name: string;
  alias?: string | null;
  name_source?: string;
  ip: string;
  container?: string;
  interface?: string;
  endpoint?: string | null;
  online: boolean;
  last_handshake: number;
  last_active: number;
  last_seen: number;
  download_total: number;
  upload_total: number;
  download_rate: number;
  upload_rate: number;
  sparkline: number[];
}

export interface ActivityEvent {
  ts: number;
  type: string;
  name: string;
  ip: string;
  endpoint?: string | null;
}

export interface Overview {
  server: {
    name: string;
    containers: string[];
    status: number;
    last_scrape: number;
    error?: string | null;
    online_window: number;
    collected_since?: number | null;
    now: number;
  };
  range: { key: string; seconds: number; bucket: number };
  summary: {
    online: number;
    active_24h: number;
    active_30d: number;
    total_peers: number;
    mau_abs: number;
    download_total: number;
    upload_total: number;
    download_rate: number;
    upload_rate: number;
  };
  series: {
    timestamps: number[];
    online: (number | null)[];
    download_rate: (number | null)[];
    upload_rate: (number | null)[];
  };
  peers: ActivityPeer[];
  events: ActivityEvent[];
}

export interface GeneratedConfig {
  protocol?: string;
  native_config?: string;
  client_json?: any;
  vpn_url?: string;
  qr_svg?: string | null;
  qr_svgs?: string[];
  vless_url?: string;
  vless_qr_svg?: string | null;
  endpoint_host?: string;
  endpoint_port?: number;
  server_public_key?: string;
  short_id?: string;
  sni?: string;
  flow?: string;
  fingerprint?: string;
  security?: string;
  network?: string;
  dns?: string;
  client_ip?: string;
  uuid?: string;
  via?: string;
  cloudflare?: boolean;
  connect_host?: string;
  ws_path?: string;
}
