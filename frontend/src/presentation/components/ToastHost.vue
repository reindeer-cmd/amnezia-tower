<script setup lang="ts">
import { useUiStore } from "../../application/stores/ui";
import AppIcon from "./AppIcon.vue";

const ui = useUiStore();
</script>

<template>
  <div class="toast-host" aria-live="polite">
    <TransitionGroup name="toast">
      <div v-for="toast in ui.toasts" :key="toast.id" class="toast-item" :class="toast.kind">
        <AppIcon :name="toast.kind === 'err' ? 'alert' : toast.kind === 'warn' ? 'info' : 'check'" :size="16" />
        <span>{{ toast.message }}</span>
        <button type="button" class="toast-x" @click="ui.dismissToast(toast.id)">
          <AppIcon name="x" :size="14" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>
