<script setup lang="ts">
defineProps<{
  left: string;
  leftName: string;
  right: string;
  rightName: string;
  rightNote?: string;
}>();
</script>

<template>
  <div class="hw-lanes">
    <section class="hw-lane">
      <h4 class="hw-lane__title">
        <span class="hw-label">{{ left }}</span>
        <span class="hw-lane__name">{{ leftName }}</span>
      </h4>
      <slot name="left" />
    </section>
    <section class="hw-lane hw-lane--far">
      <h4 class="hw-lane__title">
        <span class="hw-label">{{ right }}</span>
        <span class="hw-lane__name">{{ rightName }}</span>
        <span v-if="rightNote !== undefined" class="hw-lane__note">{{ rightNote }}</span>
      </h4>
      <slot name="right" />
    </section>
  </div>
  <div v-if="$slots.default" class="hw-exchange">
    <slot />
  </div>
</template>
