<script setup lang="ts">
import { computed } from "vue";

import { useBeats } from "./context";
import type { FigureProps } from "./context";
import LinkFigure from "./LinkFigure.vue";
import LogRow from "./LogRow.vue";
import RecordCard from "./RecordCard.vue";
import SliderMark from "./SliderMark.vue";
import Wire from "./Wire.vue";

const props = defineProps<FigureProps>();
const { at, during } = useBeats(props);

const commandMoving = computed(() => during(0, 1) || during(2, 1) || during(2, 5));
const eventMoving = computed(
  () => during(0, 3) || during(1, 2) || during(2, 3) || during(2, 7) || during(3, 2),
);
const eventPill = computed(() =>
  props.state === 1 || props.state === 3 ? "17 records" : "output",
);
</script>

<template>
  <LinkFigure wide-left left="Client" left-note="marimo-export" right="Host" right-note="marimo">
    <template #left>
      <RecordCard kind="state" id="weekly" fresh :badge="at(3, 4) ? 'staged' : 'capturing'">
        <div class="hw-rows">
          <span class="hw-rows__key">inputs</span>
          <span class="hw-in" :class="{ 'is-on': at(0, 4) }">
            {"days":7} <span class="hw-dim">baseline</span>
          </span>
          <span class="hw-rows__key">notebook</span>
          <span class="hw-in" :class="{ 'is-on': at(1, 3) }">17 records</span>
          <span class="hw-rows__key">summary</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 4) }"> 32 B, b6054216cad7 </span>
          <span class="hw-rows__key">report</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 8) }"> 172 B, 62d4a3e0b52a </span>
          <span class="hw-rows__key">check</span>
          <span class="hw-in" :class="{ 'is-on': at(3, 3) }">unchanged</span>
          <span class="hw-rows__key">document</span>
          <span class="hw-in" :class="{ 'is-on': at(3, 4) }">7077 B, 3660c7f1c3b0</span>
        </div>
      </RecordCard>
    </template>

    <template #wires>
      <Wire kind="command" pill="POST" :idle="state === 1 || state === 3" :moving="commandMoving" />
      <Wire kind="event" :pill="eventPill" :moving="eventMoving" />
    </template>

    <template #right>
      <RecordCard stacked kind="variable" id="days" badge="1f8bcbdf · 0" :fresh="state === 0">
        <SliderMark :value="7" note="MJUe-0" />
      </RecordCard>
      <RecordCard
        stacked
        kind="variable"
        id="summary"
        clip
        badge="e282c062 · 0"
        :fresh="state === 1 || (state === 2 && !at(2, 5))"
      >
        {'days': 7, 'label': 'Last 7 days'}
      </RecordCard>
      <RecordCard
        stacked
        kind="variable"
        id="report"
        clip
        badge="48040621 · 0"
        :fresh="state === 1 || at(2, 5)"
      >
        &lt;span class="markdown prose dark:prose-invert cont
      </RecordCard>
    </template>

    <template #log>
      <template v-if="state === 0">
        <LogRow status="202" :on="at(0, 2)">
          POST B/runtime/execute <span class="hw-dim">days.value as application/json</span>
        </LogRow>
        <LogRow kind="event" :on="at(0, 4)">
          output envelope 241 B, decoded payload application/json, 1 B: 7
        </LogRow>
      </template>
      <template v-else-if="state === 1 || state === 3">
        <LogRow status="200" :on="at(state, 1)">
          GET
          B/events?kinds=notebook%2Ccell%2Cdocument%2Cruntime%2Crun%2Cexecution%2Cvariable%2Cinput
        </LogRow>
        <LogRow v-if="state === 1" kind="event" :on="at(1, 3)">
          17 records kept, ready c6b4ea6f-101
        </LogRow>
        <LogRow v-else kind="event" :on="at(3, 3)">
          the same 17 records, ready c6b4ea6f-137
        </LogRow>
      </template>
      <template v-else>
        <LogRow status="202" :on="at(2, 2)">
          POST B/runtime/execute <span class="hw-dim">summary, accept application/json</span>
        </LogRow>
        <LogRow kind="event" :on="at(2, 4)">
          output envelope 282 B, decoded payload application/json, 32 B
        </LogRow>
        <LogRow status="202" :on="at(2, 6)">
          POST B/runtime/execute <span class="hw-dim">report, accept []</span>
        </LogRow>
        <LogRow kind="event" :on="at(2, 8)">output text/markdown, 172 B</LogRow>
        <LogRow kind="note" :on="at(2, 8)">
          the client checks revisions e282c062 · 0 and 48040621 · 0
        </LogRow>
      </template>
    </template>
  </LinkFigure>
</template>
