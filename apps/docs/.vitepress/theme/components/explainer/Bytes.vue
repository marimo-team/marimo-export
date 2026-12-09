<script setup lang="ts">
withDefaults(defineProps<{ on?: boolean; text: string }>(), { on: true });
</script>

<template>
  <span class="hw-bytes" :class="{ 'is-on': on }" :aria-label="text" role="img">
    <span
      v-for="(character, index) in text"
      :key="index"
      class="hw-bytes__cell"
      :style="{ '--i': index }"
      aria-hidden="true"
      >{{ character }}</span
    >
  </span>
</template>
