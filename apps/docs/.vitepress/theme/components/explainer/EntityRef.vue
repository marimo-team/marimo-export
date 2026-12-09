<script setup lang="ts">
import { pinned, useLinking } from "./link";
import "./explainer.css";

defineProps<{
  /** The entity to highlight: `days`, `summary`, or `report`. */
  e: string;
}>();

useLinking();
</script>

<template>
  <button type="button" class="hw-ref hw-e" :data-e="e" :aria-pressed="pinned === e">
    <slot />
  </button>
</template>
