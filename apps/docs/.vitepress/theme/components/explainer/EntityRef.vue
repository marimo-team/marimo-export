<script setup lang="ts">
import { computed } from "vue";

import { pinned, sameTarget, useLinking } from "./link";
import "./explainer.css";

const props = defineProps<{
  /** The entity to highlight: `days`, `summary`, or `report`. */
  e?: string;
  /** The state to narrow the highlight to: `weekly` or `monthly`. */
  s?: string;
}>();

const target = computed(() => ({ e: props.e, s: props.s }));
useLinking();
</script>

<template>
  <button
    type="button"
    class="hw-ref hw-e"
    :data-e="e"
    :data-s="s"
    :aria-pressed="sameTarget(pinned, target)"
  >
    <slot />
  </button>
</template>
