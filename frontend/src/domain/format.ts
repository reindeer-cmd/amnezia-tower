export function formatBytes(value: unknown, perSecond = false): string {
  let n = Number(value);
  if (!Number.isFinite(n) || n === 0) n = 0;
  const negative = n < 0;
  n = Math.abs(n);
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  let text: string;
  if (i === 0) text = Math.round(n).toString();
  else if (n >= 100) text = n.toFixed(0);
  else if (n >= 10) text = n.toFixed(1);
  else text = n.toFixed(2);
  return (negative ? "-" : "") + text + " " + units[i] + (perSecond ? "/s" : "");
}

export function formatNumber(value: unknown): string {
  return (Number(value) || 0).toLocaleString();
}

export function formatGB(value: unknown): string {
  const v = Number(value) || 0;
  if (!v) return "0";
  return v >= 100 ? v.toFixed(0) : v.toFixed(2).replace(/\.?0+$/, "");
}

export function fmtUptime(seconds: unknown): string {
  if (seconds == null) return "—";
  let s = Math.max(0, Math.floor(Number(seconds) || 0));
  const d = Math.floor(s / 86400);
  s %= 86400;
  const h = Math.floor(s / 3600);
  s %= 3600;
  const m = Math.floor(s / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${m}m`;
}

export function percent(used: unknown, total: unknown): string {
  if (!total || used == null) return "—";
  return Math.round((Number(used) / Number(total)) * 100) + "%";
}

export function relTime(tsSec: number): string {
  if (!tsSec) return "never";
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - Number(tsSec));
  if (diff < 5) return "just now";
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 30 * 86400) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(Number(tsSec) * 1000).toLocaleDateString();
}

export function fullDate(tsSec?: number | null): string {
  if (!tsSec) return "never";
  return new Date(Number(tsSec) * 1000).toLocaleString();
}

export function formatLogTime(tsSec: number): string {
  const d = new Date(Number(tsSec) * 1000);
  if (Number.isNaN(d.getTime())) return "";
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay
    ? d.toLocaleTimeString(undefined, { hour12: false })
    : d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
}

export function axisLabel(tsSec: number, rangeKey: string): string {
  const d = new Date(Number(tsSec) * 1000);
  if (rangeKey === "7d" || rangeKey === "30d") {
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

export function initials(name?: string): string {
  const cleaned = String(name || "").replace(/[^A-Za-z0-9 ]/g, " ").trim();
  if (!cleaned) return "P";
  const parts = cleaned.split(/\s+/);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return cleaned.slice(0, 2).toUpperCase();
}

export function shortKey(key?: string | null): string {
  if (!key) return "—";
  return key.length > 18 ? `${key.slice(0, 8)}…${key.slice(-4)}` : key;
}

export function safeFileName(name?: string): string {
  return String(name || "amnezia").replace(/[^A-Za-z0-9_.-]+/g, "_") || "amnezia";
}

export function parseApiError(err: unknown): string {
  if (err && typeof err === "object" && "message" in err) return String((err as any).message);
  if (typeof err === "string") return err;
  return "Unexpected error";
}

export function niceMax(value: number, integer: boolean, binary: boolean): number {
  const v = Number(value);
  if (!Number.isFinite(v) || v <= 0) return 1;
  if (binary) {
    const exp = Math.floor(Math.log(v) / Math.log(1024));
    const base = Math.pow(1024, exp);
    const f = v / base;
    const steps = [1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024];
    const nf = steps.find((step) => step >= f) || 1024;
    return nf * base;
  }
  const exp = Math.floor(Math.log10(v));
  const f = v / Math.pow(10, exp);
  let nf: number;
  if (f <= 1) nf = 1;
  else if (f <= 2) nf = 2;
  else if (f <= 2.5) nf = 2.5;
  else if (f <= 5) nf = 5;
  else nf = 10;
  let res = nf * Math.pow(10, exp);
  if (integer) res = Math.max(1, Math.ceil(res));
  return res;
}

export interface ChartSegmentPoint {
  i: number;
  v: number;
}

export function segmentsOf(values: (number | null | undefined)[]): ChartSegmentPoint[][] {
  const segments: ChartSegmentPoint[][] = [];
  let current: ChartSegmentPoint[] = [];
  values.forEach((raw, i) => {
    const v = raw === null || raw === undefined ? NaN : Number(raw);
    if (!Number.isFinite(v)) {
      if (current.length) {
        segments.push(current);
        current = [];
      }
    } else {
      current.push({ i, v });
    }
  });
  if (current.length) segments.push(current);
  return segments;
}
