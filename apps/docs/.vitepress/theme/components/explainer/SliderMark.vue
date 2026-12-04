<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ note?: string; value: number }>();

// The quickstart slider runs from 1 to 30.
const left = computed(() => `${((props.value - 1) / 29) * 100}%`);
</script>

<template>
  <span class="hw-slider">
    <span class="hw-dim">1</span>
    <span class="hw-slider__track" aria-hidden="true">
      <span class="hw-slider__thumb" :style="{ left }" />
    </span>
    <span class="hw-dim">30</span>
  </span>
  <span class="hw-slider__reading">
    value <span class="hw-slider__value">{{ value }}</span>
    <span v-if="note !== undefined" class="hw-slider__note">{{ note }}</span>
  </span>
</template>
