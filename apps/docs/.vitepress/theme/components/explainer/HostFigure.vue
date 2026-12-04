<script setup lang="ts">
import { computed } from "vue";

import { useBeats } from "./context";
import type { FigureProps } from "./context";
import LinkFigure from "./LinkFigure.vue";
import LogRow from "./LogRow.vue";
import RecordCard from "./RecordCard.vue";
import Wire from "./Wire.vue";

const props = defineProps<FigureProps>();
const { at, during } = useBeats(props);

const hostRun = computed(() => {
  if (at(3, 6)) {
    return "completed";
  }
  return at(3, 4) ? "running" : "queued";
});
const clientRun = computed(() => {
  if (at(3, 8)) {
    return "completed";
  }
  return at(3, 6) ? "running" : "queued";
});
const commandPill = computed(() => {
  if (props.state === 2) {
    return "PUT";
  }
  return props.state === 3 ? "POST" : undefined;
});
const eventPill = computed(() => {
  if (props.state === 1) {
    return "notebook";
  }
  if (props.state === 2) {
    return "runtime";
  }
  if (props.state === 3) {
    if (props.tick >= 7) {
      return "completed";
    }
    return props.tick >= 5 ? "running" : "queued";
  }
  return props.state === 4 ? "variable" : undefined;
});
const eventMoving = computed(
  () =>
    during(1, 2) || during(2, 3) || during(3, 3) || during(3, 5) || during(3, 7) || during(4, 2),
);
</script>

<template>
  <LinkFigure left="Client" left-note="marimo-export" right="Host" right-note="marimo">
    <template #left>
      <template v-if="state <= 2">
        <RecordCard
          stacked
          kind="notebook"
          id="nb-nbh8tkby5vbkvbke"
          ghost="nothing yet"
          :on="at(1, 3)"
          :fresh="state === 1"
        >
          report.py
        </RecordCard>
        <RecordCard
          stacked
          kind="runtime"
          id="rt-5d8k3s1jna8qbjs1"
          badge="ready"
          :class="{ 'hw-later': state < 2 }"
          :on="at(2, 4)"
          :fresh="state === 2"
        >
          marimo_version 0.26.0
        </RecordCard>
      </template>
      <RecordCard
        v-else-if="state === 3"
        stacked
        kind="run"
        id="run-3zhafeftg0n2nb7v"
        ghost="no run yet"
        fresh
        :badge="clientRun"
        :on="at(3, 4)"
      >
        cells Hbol, MJUe, vblA, bkHC
        <span class="hw-in hw-line" :class="{ 'is-on': at(3, 8) }">outcome succeeded</span>
      </RecordCard>
      <template v-else>
        <RecordCard stacked kind="variable" id="days" badge="1f8bcbdf · 0" fresh :on="at(4, 3)">
          slider
        </RecordCard>
        <RecordCard stacked kind="variable" id="summary" badge="e282c062 · 0" fresh :on="at(4, 3)">
          {'days': 7, 'label': 'Last 7 days'}
        </RecordCard>
        <RecordCard stacked kind="variable" id="report" badge="48040621 · 0" fresh :on="at(4, 3)">
          &lt;span class="markdown prose dark:prose-invert cont
        </RecordCard>
      </template>
    </template>

    <template #wires>
      <Wire
        kind="command"
        :idle="state !== 2 && state !== 3"
        :pill="commandPill"
        :moving="during(2, 1) || during(3, 1)"
      />
      <Wire kind="event" :idle="state === 0" :pill="eventPill" :moving="eventMoving" />
    </template>

    <template #right>
      <template v-if="state <= 2">
        <RecordCard stacked kind="notebook" id="nb-nbh8tkby5vbkvbke" :on="at(0, 1)"
          >report.py</RecordCard
        >
        <RecordCard
          stacked
          kind="runtime"
          id="rt-5d8k3s1jna8qbjs1"
          :badge="at(2, 3) ? 'ready' : 'starting'"
          :class="{ 'hw-later': state < 2 }"
          :on="at(2, 2)"
          :fresh="state === 2"
        >
          marimo_version {{ at(2, 3) ? "0.26.0" : "null" }}
        </RecordCard>
      </template>
      <RecordCard
        v-else-if="state === 3"
        stacked
        kind="run"
        id="run-3zhafeftg0n2nb7v"
        fresh
        :badge="hostRun"
        :on="at(3, 2)"
      >
        cells Hbol, MJUe, vblA, bkHC
        <span class="hw-in hw-line" :class="{ 'is-on': at(3, 6) }">outcome succeeded</span>
      </RecordCard>
      <template v-else>
        <RecordCard stacked kind="variable" id="days" badge="1f8bcbdf · 0">slider</RecordCard>
        <RecordCard stacked kind="variable" id="summary" badge="e282c062 · 0">
          {'days': 7, 'label': 'Last 7 days'}
        </RecordCard>
        <RecordCard stacked kind="variable" id="report" badge="48040621 · 0">
          &lt;span class="markdown prose dark:prose-invert cont
        </RecordCard>
      </template>
    </template>

    <template #log>
      <template v-if="state === 0">
        <LogRow kind="note" :on="at(0, 2)">marimo edit, pid 72725</LogRow>
        <LogRow kind="note" :on="at(0, 2)">http://127.0.0.1:54248/api/marimo/v1</LogRow>
      </template>
      <template v-else-if="state === 1">
        <LogRow status="200" :on="at(1, 1)">
          GET /api/marimo/v1/events?kinds=host%2Cproject%2Cnotebook
        </LogRow>
        <LogRow kind="event" :on="at(1, 3)">records host, project, notebook</LogRow>
        <LogRow kind="event" :on="at(1, 3)">ready {}, cursor c6b4ea6f-2</LogRow>
      </template>
      <template v-else-if="state === 2">
        <LogRow status="202" :on="at(2, 2)">PUT B/runtime</LogRow>
        <LogRow kind="event" :on="at(2, 4)">runtime rt-5d8k3s1jna8qbjs1 ready</LogRow>
      </template>
      <template v-else-if="state === 3">
        <LogRow status="202" :on="at(3, 2)">POST B/runtime/runs</LogRow>
        <LogRow kind="note" :on="at(3, 2)">
          {"id":"Hbol","etag":"48d6363150d6281c"} and three more cells
        </LogRow>
        <LogRow kind="event" :on="at(3, 4)">run queued, cursor c6b4ea6f-16</LogRow>
        <LogRow kind="event" :on="at(3, 6)">run running, cursor c6b4ea6f-27</LogRow>
        <LogRow kind="event" :on="at(3, 8)">run completed, cursor c6b4ea6f-57</LogRow>
      </template>
      <template v-else>
        <LogRow status="200" :on="at(4, 1)">GET B/events?kinds=variable</LogRow>
        <LogRow kind="event" :on="at(4, 3)">variables named mo, days, summary, report</LogRow>
        <LogRow kind="note" :on="at(4, 3)">
          summary has id e282c062-1f98-4b34-aaa3-0b2069b426b7-variable-summary
        </LogRow>
        <LogRow kind="event" :on="at(4, 3)">ready {}, cursor c6b4ea6f-63</LogRow>
      </template>
    </template>
  </LinkFigure>
</template>

<style scoped>
.hw-line {
  display: block;
}
</style>
