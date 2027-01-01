<script setup lang="ts">
import { computed, ref } from "vue";
import { axisLabel, fullDate, niceMax, segmentsOf } from "../../domain/format";

interface Series {
  name: string;
  values: (number | null)[];
  color: string;
  area?: boolean;
}

const props = withDefaults(
  defineProps<{
    timestamps: number[];
    series: Series[];
    rangeKey: string;
    ariaLabel?: string;
    integer?: boolean;
    binary?: boolean;
    yFormat: (value: number) => string;
    valueFormat: (value: number) => string;
  }>(),
  { ariaLabel: "Chart", integer: false, binary: false },
);

const W = 720;
const H = 240;
const m = { top: 16, right: 14, bottom: 28, left: 56 };
const plotW = W - m.left - m.right;
const plotH = H - m.top - m.bottom;
const hoverIndex = ref<number | null>(null);
const root = ref<HTMLElement | null>(null);

const n = computed(() => props.timestamps.length);
const maxValue = computed(() => {
  let max = 0;
  for (const s of props.series) {
    for (const raw of s.values) {
      const v = raw == null ? NaN : Number(raw);
      if (Number.isFinite(v)) max = Math.max(max, v);
    }
  }
  return max;
});
const yMax = computed(() => niceMax(maxValue.value, props.integer, props.binary));
const xAt = (i: number) => (n.value <= 1 ? m.left + plotW / 2 : m.left + (i / (n.value - 1)) * plotW);
const yAt = (v: number) => m.top + plotH - (Math.max(0, v) / yMax.value) * plotH;

const gridLines = computed(() => {
  const ticks = 4;
  const out: { y: number; label: string }[] = [];
  for (let i = 0; i <= ticks; i += 1) {
    const value = (yMax.value * i) / ticks;
    out.push({ y: yAt(value), label: props.yFormat(value) });
  }
  return out;
});

const xLabels = computed(() => {
  const count = n.value;
  if (!count) return [] as { x: number; label: string; anchor: string }[];
  const idxSet = new Set<number>();
  if (count <= 5) {
    for (let i = 0; i < count; i += 1) idxSet.add(i);
  } else {
    [0, 0.25, 0.5, 0.75, 1].forEach((p) => idxSet.add(Math.round((count - 1) * p)));
  }
  return Array.from(idxSet)
    .sort((a, b) => a - b)
    .map((idx) => ({
      x: xAt(idx),
      label: axisLabel(props.timestamps[idx], props.rangeKey),
      anchor: count === 1 ? "middle" : idx === 0 ? "start" : idx === count - 1 ? "end" : "middle",
    }));
});

const renderedSeries = computed(() =>
  props.series.map((s) => {
    const segments = segmentsOf(s.values || []);
    return {
      ...s,
      segments: segments.map((seg) => {
        const line = seg
          .map((p, i) => `${i === 0 ? "M" : "L"}${xAt(p.i).toFixed(1)} ${yAt(p.v).toFixed(1)}`)
          .join(" ");
        let area = "";
        if (s.area && seg.length) {
          const first = seg[0];
          const last = seg[seg.length - 1];
          area =
            `M ${xAt(first.i).toFixed(1)} ${(m.top + plotH).toFixed(1)} ` +
            seg.map((p) => `L ${xAt(p.i).toFixed(1)} ${yAt(p.v).toFixed(1)}`).join(" ") +
            ` L ${xAt(last.i).toFixed(1)} ${(m.top + plotH).toFixed(1)} Z`;
        }
        return { points: seg, line, area };
      }),
    };
  }),
);

const hoverX = computed(() => (hoverIndex.value == null ? 0 : xAt(hoverIndex.value)));
const hoverRows = computed(() => {
  const idx = hoverIndex.value;
  if (idx == null) return [];
  return props.series.map((s) => {
    const raw = s.values[idx];
    const ok = raw !== null && raw !== undefined && Number.isFinite(Number(raw));
    return { name: s.name, color: s.color, value: ok ? props.valueFormat(Number(raw)) : "no data", ok };
  });
});

function onMove(event: PointerEvent) {
  if (!root.value || !n.value) return;
  const rect = root.value.getBoundingClientRect();
  const px = ((event.clientX - rect.left) / rect.width) * W;
  if (n.value <= 1) hoverIndex.value = 0;
  else {
    const ratio = (px - m.left) / plotW;
    hoverIndex.value = Math.max(0, Math.min(n.value - 1, Math.round(ratio * (n.value - 1))));
  }
}
function onLeave() {
  hoverIndex.value = null;
}
</script>

<template>
  <div ref="root" class="chart-root" @pointermove="onMove" @pointerleave="onLeave">
    <svg :viewBox="`0 0 ${W} ${H}`" role="img" :aria-label="ariaLabel">
      <line
        v-for="(g, i) in gridLines"
        :key="'g' + i"
        class="grid-line"
        :x1="m.left"
        :y1="g.y"
        :x2="m.left + plotW"
        :y2="g.y"
      />
      <text
        v-for="(g, i) in gridLines"
        :key="'gl' + i"
        class="axis-text"
        :x="m.left - 9"
        :y="g.y + 3.5"
        text-anchor="end"
      >
        {{ g.label }}
      </text>
      <text
        v-for="(x, i) in xLabels"
        :key="'xl' + i"
        class="axis-text"
        :x="x.x"
        :y="H - 7"
        :text-anchor="x.anchor"
      >
        {{ x.label }}
      </text>
      <g v-for="(s, si) in renderedSeries" :key="'s' + si">
        <template v-for="(seg, gi) in s.segments" :key="'seg' + si + '-' + gi">
          <path v-if="s.area && seg.area" class="area-path" :d="seg.area" :fill="s.color" />
          <circle
            v-if="seg.points.length === 1"
            :cx="xAt(seg.points[0].i)"
            :cy="yAt(seg.points[0].v)"
            r="2.6"
            :fill="s.color"
          />
          <path v-else class="line-path" :d="seg.line" :stroke="s.color" />
        </template>
      </g>
      <template v-if="hoverIndex != null">
        <line class="hover-line" :x1="hoverX" :y1="m.top" :x2="hoverX" :y2="m.top + plotH" />
        <circle
          v-for="(s, si) in renderedSeries"
          :key="'hd' + si"
          :cx="hoverX"
          :cy="yAt(Number(s.values[hoverIndex] ?? 0))"
          r="3.8"
          :fill="s.color"
          class="hover-dot"
          :style="{ display: s.values[hoverIndex] == null || !Number.isFinite(Number(s.values[hoverIndex])) ? 'none' : '' }"
        />
      </template>
    </svg>
    <div
      v-if="hoverIndex != null"
      class="chart-tooltip"
      :style="{ left: `min(${Math.max(12, (hoverX / W) * 100)}%, calc(100% - 170px))` }"
    >
      <div class="tt-time">{{ fullDate(timestamps[hoverIndex]) }}</div>
      <div v-for="(row, i) in hoverRows" :key="i" class="tt-row">
        <span><i class="tt-dot" :style="{ background: row.color }"></i>{{ row.name }}</span>
        <b>{{ row.value }}</b>
      </div>
    </div>
  </div>
</template>
