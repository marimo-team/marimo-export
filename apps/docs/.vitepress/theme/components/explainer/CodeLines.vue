<script setup lang="ts">
defineProps<{
  /** Highlighted HTML, one string per line, from `snippets.ts`. */
  lines: ReadonlyArray<string>;
}>();
</script>

<template>
  <pre class="hw-code"><code><span
        v-for="(line, index) in lines"
        :key="index"
        class="hw-code__line"
        v-html="line"
/></code></pre>
</template>
