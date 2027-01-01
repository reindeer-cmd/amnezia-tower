export const PANEL_SERVICES = ["awg", "xray", "telegram_mt", "telegram_web"] as const;

export const SERVICE_LABELS: Record<string, string> = {
  awg: "AmneziaWG",
  xray: "Xray VLESS",
  cloudflare: "Cloudflare Worker",
  dns: "Amnezia DNS",
  telegram_mt: "Telegram MTProxy",
  telegram_web: "Telegram Web Proxy",
};

export const SERVICE_ICONS: Record<string, string> = {
  awg: "shield",
  xray: "activity",
  cloudflare: "cloud",
  dns: "globe",
  telegram_mt: "send",
  telegram_web: "message",
};

export const RANGES = ["1h", "6h", "24h", "7d", "30d"] as const;

export const REFRESH_OPTIONS = [
  { label: "Auto 5s", value: 5000 },
  { label: "Auto 10s", value: 10000 },
  { label: "Auto 30s", value: 30000 },
  { label: "Paused", value: 0 },
];
