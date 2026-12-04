<script setup lang="ts">
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import RecordCard from "./RecordCard.vue";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);
</script>

<template>
  <div v-if="state === 0" class="hw-stack">
    <RecordCard kind="cell" id="Hbol" badge="v1">import marimo as mo</RecordCard>
    <RecordCard kind="cell" id="MJUe" badge="v1" :fresh="at(0, 1)">
      <b>days</b> = mo.ui.slider(1, 30, value=7, label="Days")
    </RecordCard>
    <RecordCard kind="cell" id="vblA" badge="v1" :fresh="at(0, 2)">
      <b>summary</b> = {"days":
      <span class="hw-use" :class="{ 'is-on': at(0, 2) }">days</span>.value, "label": f"Last {<span
        class="hw-use"
        :class="{ 'is-on': at(0, 2) }"
        >days</span
      >.value} days"}
    </RecordCard>
    <RecordCard kind="cell" id="bkHC" badge="v1" :fresh="at(0, 3)">
      <b>report</b> = mo.md(f"## {<span class="hw-use" :class="{ 'is-on': at(0, 3) }">summary</span
      >['label']}\n\nSelected window: **{<span class="hw-use" :class="{ 'is-on': at(0, 3) }"
        >days</span
      >.value} days**")
    </RecordCard>
  </div>

  <div v-else class="hw-stack">
    <div class="hw-file">
      <div class="hw-file__name">report.plan.yaml</div>
      <span class="hw-file__line" :class="{ 'is-dim': state !== 1 }">default_state: weekly</span>
      <span class="hw-file__line" :class="{ 'is-dim': state !== 1 }">states:</span>
      <span class="hw-file__line hw-file__line--1" :class="{ 'is-dim': state !== 1 }"
        >weekly: {}</span
      >
      <span class="hw-file__line hw-file__line--1" :class="{ 'is-dim': state !== 1 }"
        >monthly:</span
      >
      <span class="hw-file__line hw-file__line--2" :class="{ 'is-dim': state !== 1 }"
        >days: 30</span
      >
      <span class="hw-file__line" :class="{ 'is-dim': state !== 2 }">outputs: []</span>
      <span class="hw-file__line is-dim">widgets: false</span>
      <span class="hw-file__line" :class="{ 'is-dim': state !== 2 }">reads:</span>
      <span class="hw-file__line hw-file__line--1" :class="{ 'is-dim': state !== 2 }"
        >summary: { variable: summary, accept: [application/json] }</span
      >
      <span class="hw-file__line hw-file__line--1" :class="{ 'is-dim': state !== 2 }"
        >report: { variable: report }</span
      >
    </div>

    <div class="hw-pair hw-pair--stack">
      <RecordCard
        kind="state"
        id="weekly"
        badge="default"
        ghost=""
        :on="at(1, 1)"
        :fresh="state === 1"
      >
        <div class="hw-rows">
          <span class="hw-rows__key">inputs</span>
          <span>{"days":7} <span class="hw-dim">baseline</span></span>
          <span class="hw-rows__key">summary</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 1) }">application/json</span>
          <span class="hw-rows__key">report</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 2) }">display form</span>
        </div>
      </RecordCard>
      <RecordCard kind="state" id="monthly" ghost="" :on="at(1, 2)" :fresh="state === 1">
        <div class="hw-rows">
          <span class="hw-rows__key">inputs</span>
          <span>{"days":30}</span>
          <span class="hw-rows__key">summary</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 1) }">application/json</span>
          <span class="hw-rows__key">report</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 2) }">display form</span>
        </div>
      </RecordCard>
    </div>
  </div>
</template>

<style scoped>
.hw-use {
  transition: color 0.3s ease;
}

.hw-use.is-on {
  color: var(--vp-c-brand-1);
  font-weight: 700;
}
</style>
