<script setup lang="ts">
withDefaults(
  defineProps<{
    /** False until the response has arrived. Hides the status until then. */
    answered?: boolean;
    /** `out` leaves the left lane. `in` returns to it. */
    dir?: "out" | "in";
    /** Draws the row as an event on a stream. */
    event?: boolean;
    /** True while the packet travels along the row. */
    moving?: boolean;
    on?: boolean;
    status?: string;
  }>(),
  { answered: true, dir: "out", event: false, moving: false, on: true },
);
</script>

<template>
  <div
    class="hw-msg hw-in"
    :class="[`hw-msg--${dir}`, { 'hw-msg--event': event, 'is-on': on, 'is-moving': moving }]"
  >
    <span class="hw-msg__label">
      <span class="visually-hidden">{{ event ? "Event: " : "Request: " }}</span>
      <slot />
    </span>
    <span class="hw-msg__track" aria-hidden="true">
      <span class="hw-msg__packet" />
    </span>
    <span v-if="status !== undefined" class="hw-msg__status hw-in" :class="{ 'is-on': answered }">
      {{ status }}
    </span>
    <span v-if="$slots.note" class="hw-msg__note">
      <slot name="note" />
    </span>
  </div>
</template>
