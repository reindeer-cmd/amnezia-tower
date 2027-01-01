/* Shared API + small UI helpers. */
export function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

export function showToast(message, kind) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = message;
  el.className = "toast " + (kind || "ok");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 4000);
}

export async function api(path, options) {
  const opts = Object.assign({ headers: { "Content-Type": "application/json" } }, options || {});
  if (opts.body && typeof opts.body !== "string") opts.body = JSON.stringify(opts.body);
  const resp = await fetch(path, opts);
  let data = null;
  try { data = await resp.json(); } catch (e) { data = null; }
  if (!resp.ok) {
    const msg = (data && data.error) ? data.error : ("HTTP " + resp.status);
    throw new Error(msg);
  }
  return data;
}

export function fmtDate(value) {
  if (!value) return "—";
  if (typeof value === "number") return new Date(value * 1000).toLocaleString();
  return String(value);
}

export function shortKey(key) {
  if (!key) return "—";
  return key.length > 18 ? key.slice(0, 8) + "…" + key.slice(-4) : key;
}

export function statusBadge(status, error, missingLabel) {
  const map = {
    ok: ["online", "Online"],
    no_container: ["warn", missingLabel || "Not installed"],
    no_docker: ["warn", "Docker missing"],
    error: ["offline", "Error"],
    unknown: ["offline", "Not checked"],
  };
  const item = map[status] || map.unknown;
  const title = error ? ' title="' + esc(error) + '"' : "";
  return '<span class="badge ' + item[0] + '"' + title + ">" + item[1] + "</span>";
}

export async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(label + " copied");
  } catch (err) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); showToast(label + " copied"); } catch (e) { showToast("Copy failed", "err"); }
    ta.remove();
  }
}

export function safeFileName(name) {
  return String(name || "amnezia").replace(/[^A-Za-z0-9_.-]+/g, "_") || "amnezia";
}

export function downloadText(filename, text, mime) {
  const blob = new Blob([text || ""], { type: mime || "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function healthBadge(service) {
  const health = service && service.health || "missing";
  const label = {
    running: "Running", healthy: "Healthy", stopped: "Stopped",
    missing: "Not installed", unhealthy: "Unhealthy",
  }[health] || health;
  const cls = health === "running" || health === "healthy" ? "online" : (health === "missing" ? "offline" : "warn");
  return '<span class="badge ' + cls + '">' + esc(label) + "</span>";
}

export function serviceIcon(id) {
  return ({
    awg: "WG", xray: "XR", cloudflare: "CF", dns: "DNS",
    telegram_mt: "MT", telegram_web: "WEB",
  }[id] || "•");
}
