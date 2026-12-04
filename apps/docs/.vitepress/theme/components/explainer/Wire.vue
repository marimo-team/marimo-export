<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(
  defineProps<{
    idle?: boolean;
    kind: "command" | "event";
    label?: string;
    /** True while the pill travels along the wire. */
    moving?: boolean;
    pill?: string;
  }>(),
  { idle: false, moving: false },
);

// Each part stays on one line, so a narrow column breaks the label after the comma.
const parts = computed(() =>
  (props.label ?? (props.kind === "command" ? "command, over HTTP" : "event, on the stream")).split(
    /(?<=, )/,
  ),
);
</script>

<template>
  <div class="hw-wire" :class="[`hw-wire--${kind}`, { 'is-idle': idle }]">
    <span class="hw-wire__label">
      <span v-for="part in parts" :key="part" class="hw-nowrap">{{ part }}</span>
    </span>
    <span class="hw-wire__track" aria-hidden="true">
      <span class="hw-wire__line" />
      <span class="hw-wire__head" />
      <span v-if="pill !== undefined" class="hw-wire__pill" :class="{ 'is-moving': moving }">
        {{ pill }}
      </span>
    </span>
  </div>
</template>
