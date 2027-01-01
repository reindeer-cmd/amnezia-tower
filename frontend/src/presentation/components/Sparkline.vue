<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ values: (number | null | undefined)[] }>();
const W = 96;
const H = 28;
const pad = 2;

const paths = computed(() => {
  const nums = (props.values || []).map((v) => Number(v) || 0);
  if (!nums.length) return { line: "", area: "" };
  const max = Math.max(1, ...nums);
  const n = nums.length;
  const xAt = (i: number) => (n > 1 ? pad + (i / (n - 1)) * (W - 2 * pad) : W / 2);
  const yAt = (v: number) => H - pad - (v / max) * (H - 2 * pad);
  const pts = nums.map((v, i) => [xAt(i), yAt(v)]);
  const line = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");
  const area =
    `M ${pts[0][0].toFixed(1)} ${H - pad} ` +
    pts.map((p) => `L ${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ") +
    ` L ${pts[n - 1][0].toFixed(1)} ${H - pad} Z`;
  return { line, area };
});
</script>

<template>
  <svg class="sparkline" :viewBox="`0 0 ${W} ${H}`" aria-hidden="true">
    <path class="spark-area" :d="paths.area" />
    <path class="spark-line" :d="paths.line" />
  </svg>
</template>
