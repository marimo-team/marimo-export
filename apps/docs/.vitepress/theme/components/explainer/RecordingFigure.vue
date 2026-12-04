<script setup lang="ts">
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import RecordCard from "./RecordCard.vue";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);
</script>

<template>
  <div class="hw-tree">
    <div class="hw-tree__root hw-mono">
      <span v-if="at(2, 4)">
        <b>dist/report/</b> <span class="hw-accent">committed, 7 files</span>
      </span>
      <span v-else>
        <b>dist/.report.staging-j1dlpzt8/</b> <span class="hw-dim">staging</span>
      </span>
    </div>

    <RecordCard
      kind="manifest"
      id="recording.json"
      badge="981 B"
      ghost="recording.json is written last"
      :on="at(1, 1)"
      :fresh="state === 1"
      checkable
      check="validated"
      :checked="at(2, 1)"
    >
      <div class="hw-rows">
        <span class="hw-rows__key">default</span>
        <span>"weekly"</span>
        <span class="hw-rows__key">inputs</span>
        <span>{"days":"control"}</span>
      </div>
    </RecordCard>

    <div class="hw-pair">
      <div class="hw-tree__branch" :class="{ 'is-linked': at(1, 2) }">
        <RecordCard
          stacked
          kind="state"
          id="states/3660c7f1c3b0….json"
          badge="7077 B"
          :on="at(0, 1)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 2)"
        >
          weekly {"days":7}
        </RecordCard>
        <RecordCard
          stacked
          kind="media"
          id="media/b6054216cad7…"
          badge="32 B"
          :on="at(0, 1)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 3)"
        >
          summary, application/json
        </RecordCard>
        <RecordCard
          stacked
          kind="media"
          id="media/62d4a3e0b52a…"
          badge="172 B"
          :on="at(0, 1)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 3)"
        >
          report, text/markdown
        </RecordCard>
      </div>
      <div class="hw-tree__branch" :class="{ 'is-linked': at(1, 2) }">
        <RecordCard
          stacked
          kind="state"
          id="states/20cf08b9d5d3….json"
          badge="7489 B"
          :on="at(0, 2)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 2)"
        >
          monthly {"days":30}
        </RecordCard>
        <RecordCard
          stacked
          kind="media"
          id="media/6c2c651db6d5…"
          badge="34 B"
          :on="at(0, 2)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 3)"
        >
          summary, application/json
        </RecordCard>
        <RecordCard
          stacked
          kind="media"
          id="media/6ed7e61c366c…"
          badge="175 B"
          :on="at(0, 2)"
          :fresh="state === 0"
          checkable
          :checked="at(2, 3)"
        >
          report, text/markdown
        </RecordCard>
      </div>
    </div>
  </div>
</template>

<style scoped>
.hw-tree {
  display: grid;
  gap: 14px;
}

.hw-tree__root {
  font-size: 12px;
}

.hw-tree__branch {
  position: relative;
  display: grid;
  gap: 8px;
  min-width: 0;
  padding-left: 12px;
}

/* A stem from the manifest down the left edge of each state's files. */
.hw-tree__branch::before {
  position: absolute;
  inset: -14px auto 18px 0;
  border-left: 1px solid var(--vp-c-divider);
  content: "";
  transition: border-color 0.3s ease;
}

.hw-tree__branch.is-linked::before {
  border-left-color: var(--vp-c-brand-1);
}
</style>
