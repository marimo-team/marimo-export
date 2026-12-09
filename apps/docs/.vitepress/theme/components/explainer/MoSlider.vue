<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{
  label?: string;
  value: number;
}>();

// The quickstart slider runs from 1 to 30.
const position = computed(() => `${((props.value - 1) / 29) * 100}%`);
</script>

<template>
  <span
    class="hw-mo-slider"
    role="img"
    :aria-label="`The Days slider at ${value}, in a range from 1 to 30`"
  >
    <span v-if="label !== undefined" class="hw-mo-slider__label">{{ label }}</span>
    <span class="hw-mo-slider__track">
      <span class="hw-mo-slider__fill" :style="{ width: position }" />
      <span class="hw-mo-slider__thumb" :style="{ left: position }" />
    </span>
  </span>
</template>
