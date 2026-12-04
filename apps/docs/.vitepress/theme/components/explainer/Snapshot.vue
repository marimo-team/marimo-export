<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(
  defineProps<{
    /** True once a second stream, filtered the same way, kept the same records. */
    checked?: boolean;
    on?: boolean;
    /** How many `run` records the snapshot keeps. */
    runs?: number;
    s: string;
  }>(),
  { checked: false, on: true, runs: 1 },
);

const variables = ["mo", "days", "summary", "report"];
const groups = computed(() => [
  { kind: "notebook", count: 1 },
  { kind: "cell", count: 4 },
  { kind: "document", count: 1 },
  { kind: "runtime", count: 1 },
  { kind: "run", count: props.runs },
  { kind: "execution", count: 4 },
  { kind: "variable", count: 4 },
  { kind: "ready", count: 1 },
]);
const total = computed(() => groups.value.reduce((sum, group) => sum + group.count, 0));
const summary = computed(() =>
  groups.value.map((group) => `${group.count} ${group.kind}`).join(", "),
);
const offset = (index: number): number =>
  groups.value.slice(0, index).reduce((sum, group) => sum + group.count, 0);
</script>

<template>
  <span
    class="hw-snap"
    :class="{ 'is-on': on, 'is-checked': checked }"
    role="img"
    :aria-label="`${total} records kept: ${summary}`"
  >
    <span
      v-for="(group, index) in groups"
      :key="group.kind"
      class="hw-snap__group"
      :title="`${group.count} ${group.kind}`"
    >
      <span
        v-for="n in group.count"
        :key="n"
        class="hw-snap__cell"
        :style="{ '--i': offset(index) + n }"
        :data-e="group.kind === 'variable' && n > 1 ? variables[n - 1] : undefined"
        :data-s="group.kind === 'variable' && n > 1 ? s : undefined"
      />
    </span>
  </span>
</template>
