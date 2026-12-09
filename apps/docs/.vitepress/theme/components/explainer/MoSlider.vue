<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{
  /** The value the slider leaves when the step that shows it becomes active. */
  from?: number;
  value: number;
}>();

// The quickstart slider runs from 1 to 30.
const position = (value: number): string => `${((value - 1) / 29) * 100}%`;
const style = computed(() => ({
  "--hw-at": position(props.value),
  "--hw-from": position(props.from ?? props.value),
}));
</script>

<template>
  <span
    class="hw-mo-slider"
    role="img"
    :aria-label="`The Days slider at ${value}, in a range from 1 to 30`"
    :style="style"
  >
    <span class="hw-mo-slider__label">Days</span>
    <span class="hw-mo-slider__track">
      <span class="hw-mo-slider__fill" />
      <span class="hw-mo-slider__thumb" />
    </span>
  </span>
</template>
