<script setup lang="ts">
withDefaults(
  defineProps<{
    kind?: "command" | "event" | "note";
    on?: boolean;
    status?: string;
  }>(),
  { kind: "command", on: true },
);

const direction = { command: "→", event: "←", note: "" };
</script>

<template>
  <div class="hw-log__row hw-in" :class="[`hw-log__row--${kind}`, { 'is-on': on }]">
    <span class="hw-log__direction" aria-hidden="true">{{ direction[kind] }}</span>
    <span class="hw-log__text"><slot /></span>
    <span v-if="status !== undefined" class="hw-log__status">{{ status }}</span>
  </div>
</template>
