<script setup lang="ts">
defineProps<{
  left: string;
  leftNote?: string;
  right: string;
  rightNote?: string;
  /** Gives the left side more room than the right. */
  wideLeft?: boolean;
}>();
</script>

<template>
  <div class="hw-link" :class="{ 'hw-link--wide-left': wideLeft }">
    <div class="hw-side">
      <div class="hw-side__label">
        {{ left }}
        <span v-if="leftNote !== undefined" class="hw-side__note">{{ leftNote }}</span>
      </div>
      <slot name="left" />
    </div>
    <div class="hw-wires">
      <slot name="wires" />
    </div>
    <div class="hw-side hw-side--panel">
      <div class="hw-side__label">
        {{ right }}
        <span v-if="rightNote !== undefined" class="hw-side__note">{{ rightNote }}</span>
      </div>
      <slot name="right" />
    </div>
  </div>
  <div v-if="$slots.log" class="hw-log">
    <slot name="log" />
  </div>
</template>
