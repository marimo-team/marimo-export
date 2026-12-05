<script setup lang="ts">
withDefaults(
  defineProps<{
    /** `out` is a request from the left end. `in` is an event that returns to it. */
    dir?: "out" | "in";
    status?: string;
  }>(),
  { dir: "out" },
);
</script>

<template>
  <div class="hw-msg" :class="`hw-msg--${dir}`">
    <span class="hw-msg__label">
      <span class="visually-hidden">{{ dir === "in" ? "Event: " : "Request: " }}</span>
      <slot />
    </span>
    <span class="hw-msg__track" aria-hidden="true" />
    <span v-if="status !== undefined" class="hw-msg__status">{{ status }}</span>
    <span v-if="$slots.note" class="hw-msg__note">
      <slot name="note" />
    </span>
  </div>
</template>
