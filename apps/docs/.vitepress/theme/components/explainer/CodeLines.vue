<script setup lang="ts">
withDefaults(
  defineProps<{
    /** Line indexes that stay at full strength. Leave it out to show every line that way. */
    focus?: ReadonlyArray<number>;
    /** Highlighted HTML, one string per line, from `snippets.ts`. */
    lines: ReadonlyArray<string>;
    numbers?: boolean;
    /** How many lines have appeared. */
    shown?: number;
  }>(),
  { numbers: false, shown: Number.POSITIVE_INFINITY },
);
</script>

<template>
  <pre class="hw-code" :class="{ 'hw-code--numbered': numbers }"><code><span
        v-for="(line, index) in lines"
        :key="index"
        class="hw-code__line"
        :class="{ 'is-dim': focus !== undefined && !focus.includes(index), 'is-off': index >= shown }"
        v-html="line"
/></code></pre>
</template>
