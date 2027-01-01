/* Amnezia VPN Activity Dashboard - vanilla JS, no external dependencies. */
(function () {
  "use strict";

  const state = {
    range: "24h",
    refreshMs: 10000,
    timer: null,
    loading: false,
    data: null,
  };

  const $ = (id) => document.getElementById(id);

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function formatBytes(value, perSecond) {
    let n = Number(value);
    if (!isFinite(n) || n === 0) n = 0;
    const negative = n < 0;
    n = Math.abs(n);
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024;
      i += 1;
    }
    let text;
    if (i === 0) text = Math.round(n).toString();
    else if (n >= 100) text = n.toFixed(0);
    else if (n >= 10) text = n.toFixed(1);
    else text = n.toFixed(2);
    return (negative ? "-" : "") + text + " " + units[i] + (perSecond ? "/s" : "");
  }

  function formatNumber(value) {
    const n = Number(value) || 0;
    return n.toLocaleString();
  }

  function relTime(tsSec) {
    if (!tsSec) return "never";
    const diff = Math.max(0, Math.floor(Date.now() / 1000) - Number(tsSec));
    if (diff < 5) return "just now";
    if (diff < 60) return diff + "s ago";
    if (diff < 3600) return Math.floor(diff / 60) + "m ago";
    if (diff < 86400) return Math.floor(diff / 3600) + "h ago";
    if (diff < 30 * 86400) return Math.floor(diff / 86400) + "d ago";
    return new Date(Number(tsSec) * 1000).toLocaleDateString();
  }

  function fullDate(tsSec) {
    if (!tsSec) return "never";
    return new Date(Number(tsSec) * 1000).toLocaleString();
  }

  function axisLabel(tsSec, rangeKey) {
    const d = new Date(Number(tsSec) * 1000);
    if (rangeKey === "7d" || rangeKey === "30d") {
      return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    }
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }

  function initials(name) {
    const cleaned = String(name || "").replace(/[^A-Za-z0-9 ]/g, " ").trim();
    if (!cleaned) return "P";
    const parts = cleaned.split(/\s+/);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return cleaned.slice(0, 2).toUpperCase();
  }

  function showBanner(message) {
    const el = $("error-banner");
    el.textContent = message;
    el.classList.remove("hidden");
  }

  function hideBanner() {
    $("error-banner").classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Sparklines
  // -------------------------------------------------------------------------

  function sparklineSvg(values) {
    const w = 96;
    const h = 28;
    const pad = 2;
    const nums = (values || []).map((v) => Number(v) || 0);
    const max = Math.max(1, ...nums);
    const n = nums.length;
    const xAt = (i) => (n > 1 ? pad + (i / (n - 1)) * (w - 2 * pad) : w / 2);
    const yAt = (v) => h - pad - (v / max) * (h - 2 * pad);
    const pts = nums.map((v, i) => [xAt(i), yAt(v)]);
    const line = pts.map((p, i) => (i === 0 ? "M" : "L") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
    const area = "M " + pts[0][0].toFixed(1) + " " + (h - pad) + " " +
      pts.map((p) => "L " + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ") +
      " L " + pts[n - 1][0].toFixed(1) + " " + (h - pad) + " Z";
    return '<svg class="sparkline" viewBox="0 0 ' + w + " " + h + '" aria-hidden="true">' +
      '<path class="spark-area" d="' + area + '"/>' +
      '<path class="spark-line" d="' + line + '"/></svg>';
  }

  // -------------------------------------------------------------------------
  // Charts
  // -------------------------------------------------------------------------

  function niceMax(value, integer, binary) {
    const v = Number(value);
    if (!isFinite(v) || v <= 0) return 1;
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
    let nf;
    if (f <= 1) nf = 1;
    else if (f <= 2) nf = 2;
    else if (f <= 2.5) nf = 2.5;
    else if (f <= 5) nf = 5;
    else nf = 10;
    let res = nf * Math.pow(10, exp);
    if (integer) res = Math.max(1, Math.ceil(res));
    return res;
  }

  function segmentsOf(values) {
    const segments = [];
    let current = [];
    values.forEach((raw, i) => {
      const v = raw === null || raw === undefined ? NaN : Number(raw);
      if (!isFinite(v)) {
        if (current.length) {
          segments.push(current);
          current = [];
        }
      } else {
        current.push({ i: i, v: v });
      }
    });
    if (current.length) segments.push(current);
    return segments;
  }

  function renderChart(el, opts) {
    const rect = el.getBoundingClientRect();
    const W = Math.max(300, Math.floor(rect.width || 600));
    const H = Math.max(200, Math.floor(rect.height || 228));
    const m = { top: 16, right: 14, bottom: 28, left: 52 };
    const plotW = Math.max(10, W - m.left - m.right);
    const plotH = Math.max(10, H - m.top - m.bottom);
    const ts = opts.timestamps || [];
    const n = ts.length;

    let maxValue = 0;
    opts.series.forEach((s) => {
      s.values.forEach((raw) => {
        const v = raw === null || raw === undefined ? NaN : Number(raw);
        if (isFinite(v)) maxValue = Math.max(maxValue, v);
      });
    });
    const yMax = niceMax(maxValue, opts.integer, opts.binary);
    const yTicks = 4;

    const xAt = (i) => {
      if (n <= 1) return m.left + plotW / 2;
      return m.left + (i / (n - 1)) * plotW;
    };
    const yAt = (v) => m.top + plotH - (Math.max(0, v) / yMax) * plotH;

    let grid = "";
    for (let i = 0; i <= yTicks; i += 1) {
      const value = (yMax * i) / yTicks;
      const y = yAt(value);
      grid += '<line class="grid-line" x1="' + m.left + '" y1="' + y.toFixed(1) +
        '" x2="' + (m.left + plotW) + '" y2="' + y.toFixed(1) + '"/>';
      grid += '<text class="axis-text" x="' + (m.left - 9) + '" y="' + (y + 3.5).toFixed(1) +
        '" text-anchor="end">' + esc(opts.yFormat(value)) + "</text>";
    }

    // X axis labels.
    let xLabels = "";
    if (n > 0) {
      const idxSet = new Set();
      if (n <= 5) {
        for (let i = 0; i < n; i += 1) idxSet.add(i);
      } else {
        [0, 0.25, 0.5, 0.75, 1].forEach((p) => idxSet.add(Math.round((n - 1) * p)));
      }
      Array.from(idxSet).sort((a, b) => a - b).forEach((idx) => {
        const anchor = n === 1 ? "middle" : idx === 0 ? "start" : idx === n - 1 ? "end" : "middle";
        xLabels += '<text class="axis-text" x="' + xAt(idx).toFixed(1) + '" y="' + (H - 7) +
          '" text-anchor="' + anchor + '">' + esc(axisLabel(ts[idx], opts.rangeKey)) + "</text>";
      });
    }

    let seriesMarkup = "";
    let hoverDots = "";
    const baseY = m.top + plotH;
    opts.series.forEach((s, si) => {
      const segments = segmentsOf(s.values || []);
      segments.forEach((segment) => {
        const line = segment.map((p, idx) => {
          const cmd = idx === 0 ? "M" : "L";
          return cmd + xAt(p.i).toFixed(1) + " " + yAt(p.v).toFixed(1);
        }).join(" ");
        if (s.area) {
          const first = segment[0];
          const last = segment[segment.length - 1];
          const area = "M " + xAt(first.i).toFixed(1) + " " + baseY.toFixed(1) + " " +
            segment.map((p) => "L " + xAt(p.i).toFixed(1) + " " + yAt(p.v).toFixed(1)).join(" ") +
            " L " + xAt(last.i).toFixed(1) + " " + baseY.toFixed(1) + " Z";
          seriesMarkup += '<path class="area-path" d="' + area + '" fill="' + s.color + '"/>';
        }
        if (segment.length === 1) {
          seriesMarkup += '<circle cx="' + xAt(segment[0].i).toFixed(1) + '" cy="' + yAt(segment[0].v).toFixed(1) +
            '" r="2.6" fill="' + s.color + '"/>';
        } else {
          seriesMarkup += '<path class="line-path" d="' + line + '" stroke="' + s.color + '"/>';
        }
      });
      hoverDots += '<circle class="hover-dot" data-series="' + si + '" r="3.6" fill="' + s.color +
        '" style="display:none"/>';
    });

    el.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(opts.ariaLabel || "") + '">' +
      grid + xLabels + seriesMarkup +
      '<line class="hover-line" x1="0" y1="' + m.top + '" x2="0" y2="' + (m.top + plotH) + '" style="display:none"/>' +
      hoverDots +
      "</svg>";

    el._chart = {
      timestamps: ts,
      rangeKey: opts.rangeKey,
      series: opts.series,
      valueFormat: opts.valueFormat,
      geometry: { W: W, H: H, m: m, plotW: plotW, plotH: plotH, n: n, yMax: yMax },
    };
  }

  function attachChartHover(el) {
    const tooltip = $("chart-tooltip");

    el.addEventListener("pointermove", (event) => {
      const chart = el._chart;
      if (!chart) return;
      const g = chart.geometry;
      const n = g.n;
      if (!n) return;
      const rect = el.getBoundingClientRect();
      const px = event.clientX - rect.left;
      let idx;
      if (n <= 1) idx = 0;
      else {
        const ratio = (px - g.m.left) / g.plotW;
        idx = Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
      }
      const x = n <= 1 ? g.m.left + g.plotW / 2 : g.m.left + (idx / (n - 1)) * g.plotW;

      const hoverLine = el.querySelector(".hover-line");
      if (hoverLine) {
        hoverLine.setAttribute("x1", x.toFixed(1));
        hoverLine.setAttribute("x2", x.toFixed(1));
        hoverLine.style.display = "";
      }
      const dots = el.querySelectorAll(".hover-dot");
      chart.series.forEach((s, si) => {
        const dot = dots[si];
        if (!dot) return;
        const raw = s.values ? s.values[idx] : null;
        const v = raw === null || raw === undefined ? NaN : Number(raw);
        if (isFinite(v)) {
          const y = g.m.top + g.plotH - (Math.max(0, v) / g.yMax) * g.plotH;
          dot.setAttribute("cx", x.toFixed(1));
          dot.setAttribute("cy", y.toFixed(1));
          dot.style.display = "";
        } else {
          dot.style.display = "none";
        }
      });

      let rows = "";
      chart.series.forEach((s) => {
        const raw = s.values ? s.values[idx] : null;
        const hasValue = !(raw === null || raw === undefined) && isFinite(Number(raw));
        rows += '<div class="tt-row"><span><i class="tt-dot" style="background:' + s.color + '"></i>' +
          esc(s.name) + "</span><b>" + (hasValue ? esc(chart.valueFormat(Number(raw))) : "no data") + "</b></div>";
      });
      tooltip.innerHTML = '<div class="tt-time">' + esc(fullDate(chart.timestamps[idx])) + "</div>" + rows;
      tooltip.classList.remove("hidden");

      const ttRect = tooltip.getBoundingClientRect();
      let left = event.clientX + 16;
      let top = event.clientY + 16;
      if (left + ttRect.width > window.innerWidth - 8) left = event.clientX - ttRect.width - 16;
      if (top + ttRect.height > window.innerHeight - 8) top = event.clientY - ttRect.height - 16;
      tooltip.style.left = Math.max(8, left) + "px";
      tooltip.style.top = Math.max(8, top) + "px";
    });

    el.addEventListener("pointerleave", () => {
      const hoverLine = el.querySelector(".hover-line");
      if (hoverLine) hoverLine.style.display = "none";
      el.querySelectorAll(".hover-dot").forEach((dot) => { dot.style.display = "none"; });
      tooltip.classList.add("hidden");
    });
  }

  function renderCharts() {
    const data = state.data;
    if (!data) return;
    const series = data.series;
    renderChart($("online-chart"), {
      timestamps: series.timestamps,
      rangeKey: data.range.key,
      ariaLabel: "Online peers over time",
      integer: true,
      series: [{ name: "Online peers", values: series.online, color: "#34d399", area: true }],
      yFormat: (v) => String(Math.round(v)),
      valueFormat: (v) => (Math.round(v * 100) / 100) + " peers",
    });
    renderChart($("traffic-chart"), {
      timestamps: series.timestamps,
      rangeKey: data.range.key,
      ariaLabel: "Traffic throughput over time",
      integer: false,
      binary: true,
      series: [
        { name: "Download", values: series.download_rate, color: "#38bdf8", area: true },
        { name: "Upload", values: series.upload_rate, color: "#a78bfa", area: true },
      ],
      yFormat: (v) => formatBytes(v, true),
      valueFormat: (v) => formatBytes(v, true),
    });
  }

  // -------------------------------------------------------------------------
  // Render dashboard
  // -------------------------------------------------------------------------

  function renderPeers(peers) {
    const body = $("peers-body");
    const count = $("peer-count");
    if (!peers || !peers.length) {
      body.innerHTML = '<tr><td colspan="7" class="empty">No configured users or peers found</td></tr>';
      count.textContent = "Per-user download, upload, online status and last seen";
      return;
    }
    count.textContent = peers.length + " user" + (peers.length === 1 ? "" : "s") +
      " · " + peers.filter((p) => p.online).length + " online" +
      " · per-user download, upload, online status and last seen";

    body.innerHTML = peers.map((p) => {
      const onlineClass = p.online ? "is-online" : "";
      const badge = p.online
        ? '<span class="badge online">Online</span>'
        : '<span class="badge offline">Offline</span>';
      const seenTs = p.last_active || p.last_handshake;
      const handshake = seenTs
        ? '<span title="' + esc(fullDate(seenTs)) + '">' + esc(relTime(seenTs)) +
          "</span><small>" + esc(new Date(seenTs * 1000).toLocaleString()) + "</small>"
        : '<span class="muted">Never</span>';
      const endpoint = p.endpoint
        ? '<span class="mono" title="' + esc(p.endpoint) + '">' + esc(p.endpoint) + "</span>"
        : '<span class="muted">—</span>';
      const avatar = p.alias
        ? initials(p.name)
        : "P" + String(p.ip || "").split(".").pop().replace(/[^0-9]/g, "");
      const nameSource = p.name_source === "clients.json"
        ? "clients.json override"
        : p.name_source === "amnezia" ? "Amnezia client name" : "fallback (IP)";
      return '<tr title="Peer ID: ' + esc(p.id) + '…">' +
        '<td><div class="peer-cell"><div class="peer-avatar ' + onlineClass + '">' + esc(avatar) + "</div>" +
        '<div><div class="peer-name" title="Name source: ' + esc(nameSource) + '">' + esc(p.name) +
        '</div><div class="peer-ip">' + esc(p.ip) +
        (p.container ? " · " + esc(p.container) : "") + "</div></div></div></td>" +
        "<td>" + badge + "</td>" +
        "<td>" + endpoint + "</td>" +
        '<td class="handshake-cell">' + handshake + "</td>" +
        '<td class="num"><div class="traffic-cell"><span class="total dl-total">↓ ' +
        esc(formatBytes(p.download_total)) + '</span><span class="rate">' + esc(formatBytes(p.download_rate, true)) +
        "</span></div></td>" +
        '<td class="num"><div class="traffic-cell"><span class="total up-total">↑ ' +
        esc(formatBytes(p.upload_total)) + '</span><span class="rate">' + esc(formatBytes(p.upload_rate, true)) +
        "</span></div></td>" +
        "<td>" + sparklineSvg(p.sparkline) + "</td>" +
        "</tr>";
    }).join("");
  }

  function renderEvents(events) {
    const list = $("events-list");
    if (!events || !events.length) {
      list.innerHTML = '<div class="empty">No events yet</div>';
      return;
    }
    list.innerHTML = events.map((ev) => {
      const isConnect = ev.type === "connect";
      const icon = isConnect ? "↗" : "↘";
      const title = esc(ev.name) + " " + (isConnect ? "connected" : "disconnected");
      return '<div class="event-item">' +
        '<div class="event-icon ' + esc(ev.type) + '">' + icon + "</div>" +
        '<div class="event-body"><div class="event-title">' + title + "</div>" +
        '<div class="event-meta"><span class="mono">' + esc(ev.endpoint || ev.ip || "—") + "</span>" +
        "<span>" + esc(relTime(ev.ts)) + "</span></div></div></div>";
    }).join("");
  }

  function render() {
    const data = state.data;
    if (!data) return;
    const server = data.server;
    const summary = data.summary;

    $("server-meta").textContent = server.name + " · " +
      ((server.containers || []).join(", ") || "awg") + " · " +
      (server.last_scrape ? "scraped " + relTime(server.last_scrape) : "waiting for first scrape");

    const pill = $("status-pill");
    const statusText = $("status-text");
    pill.classList.remove("is-loading", "is-ok", "is-error");
    if (server.status === 1) {
      pill.classList.add("is-ok");
      statusText.textContent = "Live";
    } else {
      pill.classList.add("is-error");
      statusText.textContent = "Collector error";
    }

    if (server.status !== 1 && server.error) {
      showBanner("Collector error — " + server.error);
    } else if (server.status === 1) {
      hideBanner();
    }

    $("kpi-online").textContent = formatNumber(summary.online);
    $("kpi-online-sub").textContent = "handshake within " + Math.round(server.online_window / 60) + " min";
    $("kpi-dau").textContent = formatNumber(summary.active_24h);
    $("kpi-mau").textContent = formatNumber(summary.active_30d);
    $("kpi-peers").textContent = formatNumber(summary.total_peers);
    $("kpi-peers-sub").textContent = (server.containers || []).join(", ") || "on server";
    $("kpi-download-total").textContent = formatBytes(summary.download_total);
    $("kpi-upload-total").textContent = formatBytes(summary.upload_total);
    $("kpi-download-rate").textContent = formatBytes(summary.download_rate, true);
    $("kpi-upload-rate").textContent = formatBytes(summary.upload_rate, true);

    renderCharts();
    renderPeers(data.peers);
    renderEvents(data.events);

    const since = server.collected_since ? new Date(server.collected_since * 1000).toLocaleString() : "—";
    $("footer-info").textContent = "Amnezia VPN Activity Dashboard · collecting since " + since +
      " · " + server.online_window + "s online window · refreshed " +
      new Date().toLocaleTimeString();
  }

  // -------------------------------------------------------------------------
  // Data loading
  // -------------------------------------------------------------------------

  async function load(showSpinner) {
    if (state.loading) return;
    state.loading = true;
    if (showSpinner) $("refresh-btn").classList.add("is-spinning");
    try {
      const res = await fetch("/api/overview?range=" + encodeURIComponent(state.range), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      state.data = data;
      render();
    } catch (err) {
      showBanner("Failed to load dashboard data: " + (err && err.message ? err.message : String(err)));
      const pill = $("status-pill");
      pill.classList.remove("is-loading", "is-ok");
      pill.classList.add("is-error");
      $("status-text").textContent = "Offline";
    } finally {
      state.loading = false;
      if (showSpinner) {
        setTimeout(() => $("refresh-btn").classList.remove("is-spinning"), 350);
      }
    }
  }

  function schedule() {
    if (state.timer) clearInterval(state.timer);
    state.timer = null;
    if (state.refreshMs > 0) {
      state.timer = setInterval(() => {
        if (!document.hidden) load(false);
      }, state.refreshMs);
    }
  }

  function init() {
    attachChartHover($("online-chart"));
    attachChartHover($("traffic-chart"));

    $("range-controls").addEventListener("click", (event) => {
      const btn = event.target.closest(".range-btn");
      if (!btn) return;
      state.range = btn.getAttribute("data-range") || "24h";
      document.querySelectorAll(".range-btn").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
      load(true);
    });

    $("refresh-select").addEventListener("change", (event) => {
      state.refreshMs = Number(event.target.value) || 0;
      schedule();
    });

    $("refresh-btn").addEventListener("click", () => load(true));
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) load(false);
    });

    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (state.data) renderCharts();
      }, 150);
    });

    load(true);
    schedule();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
