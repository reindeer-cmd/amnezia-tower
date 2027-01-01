<script setup lang="ts">
import { onBeforeUnmount, onMounted, watch } from "vue";
import AppIcon from "./AppIcon.vue";

const props = withDefaults(defineProps<{ open: boolean; title: string; wide?: boolean }>(), { wide: false });
const emit = defineEmits<{ close: [] }>();

function onKey(event: KeyboardEvent) {
  if (event.key === "Escape" && props.open) emit("close");
}

watch(
  () => props.open,
  (open) => {
    document.body.classList.toggle("modal-open", open);
  },
);

onMounted(() => document.addEventListener("keydown", onKey));
onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKey);
  document.body.classList.remove("modal-open");
});
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="modal-backdrop" @click.self="emit('close')">
      <section class="modal-card" :class="{ 'modal-wide': wide }" role="dialog" aria-modal="true" :aria-label="title">
        <header class="modal-head">
          <h3>{{ title }}</h3>
          <button type="button" class="icon-btn" aria-label="Close" @click="emit('close')">
            <AppIcon name="x" :size="18" />
          </button>
        </header>
        <div class="modal-body">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="modal-actions modal-footer">
          <slot name="footer" />
        </footer>
      </section>
    </div>
  </Teleport>
</template>
