<script setup lang="ts">
import CodeLines from "./CodeLines.vue";

withDefaults(
  defineProps<{
    /** Steps the cell back while another cell is under discussion. */
    dim?: boolean;
    /** The variable the cell defines, when the figure tracks it. */
    e?: string;
    /** The host's id for the cell. */
    id: string;
    lines: ReadonlyArray<string>;
    running?: boolean;
  }>(),
  { dim: false, running: false },
);
</script>

<template>
  <section
    class="hw-cell"
    :class="{ 'is-dim': dim, 'is-running': running, 'hw-eb': e !== undefined }"
    :data-e="e"
    :aria-label="`Cell ${id}`"
  >
    <span class="hw-cell__id">{{ id }}</span>
    <CodeLines numbers :lines="lines" />
    <div v-if="$slots.default" class="hw-cell__out">
      <slot />
    </div>
  </section>
</template>
