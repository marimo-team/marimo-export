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

const commandMoving = computed(() => during(0, 1) || during(0, 3) || during(1, 1) || during(2, 3));
const eventMoving = computed(() => during(1, 4) || during(2, 1) || during(2, 4));
const eventPill = computed(() => {
  if (props.state === 1) {
    return "completed";
  }
  return props.tick >= 3 ? "output" : "18 records";
});
</script>

<template>
  <LinkFigure
    v-if="state <= 2"
    wide-left
    left="Client"
    left-note="marimo-export"
    right="Host"
    right-note="marimo"
  >
    <template #left>
      <RecordCard kind="state" id="monthly" fresh :badge="at(2, 7) ? 'staged' : 'capturing'">
        <div class="hw-rows">
          <span class="hw-rows__key">inputs</span>
          <span class="hw-in" :class="{ 'is-on': at(0, 5) }">{"days":30}</span>
          <span class="hw-rows__key">settled</span>
          <span class="hw-in" :class="{ 'is-on': at(1, 5) }">run-wzgkr4hqpnezr36s</span>
          <span class="hw-rows__key">notebook</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 2) }">18 records</span>
          <span class="hw-rows__key">summary</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 5) }"> 34 B, 6c2c651db6d5 </span>
          <span class="hw-rows__key">report</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 5) }"> 175 B, 6ed7e61c366c </span>
          <span class="hw-rows__key">check</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 6) }">unchanged</span>
          <span class="hw-rows__key">document</span>
          <span class="hw-in" :class="{ 'is-on': at(2, 7) }">7489 B, 20cf08b9d5d3</span>
        </div>
      </RecordCard>
    </template>

    <template #wires>
      <Wire kind="command" pill="POST" :moving="commandMoving" />
      <Wire kind="event" :idle="state === 0" :pill="eventPill" :moving="eventMoving" />
    </template>

    <template #right>
      <RecordCard
        stacked
        kind="variable"
        id="days"
        :badge="at(1, 3) ? '1f8bcbdf · 1' : '1f8bcbdf · 0'"
        :fresh="state <= 1"
      >
        <SliderMark :value="at(0, 4) ? 30 : 7" />
      </RecordCard>
      <RecordCard
        stacked
        kind="variable"
        id="summary"
        clip
        :badge="at(1, 3) ? '48cb3e95 · 0' : 'e282c062 · 0'"
        :fresh="at(1, 3)"
      >
        {{
          at(1, 3) ? "{'days': 30, 'label': 'Last 30 days'}" : "{'days': 7, 'label': 'Last 7 days'}"
        }}
      </RecordCard>
      <RecordCard
        stacked
        kind="variable"
        id="report"
        clip
        :badge="at(1, 3) ? '4e478913 · 0' : '48040621 · 0'"
        :fresh="at(1, 3)"
      >
        &lt;span class="markdown prose dark:prose-invert cont
      </RecordCard>
    </template>

    <template #log>
      <template v-if="state === 0">
        <LogRow status="401" :on="at(0, 1)">POST /api/kernel/set_ui_element_value</LogRow>
        <LogRow status="200" :on="at(0, 2)">
          GET / <span class="hw-dim">the editor page and its server token</span>
        </LogRow>
        <LogRow status="200" :on="at(0, 3)">POST /api/kernel/set_ui_element_value</LogRow>
        <LogRow kind="note" :on="at(0, 3)">{"objectIds":["MJUe-0"],"values":[30]}</LogRow>
        <LogRow kind="note" :on="at(0, 4)">{"success":true}</LogRow>
      </template>
      <template v-else-if="state === 1">
        <LogRow status="202" :on="at(1, 2)">
          POST B/runtime/execute <span class="hw-dim">{"code":"pass"}</span>
        </LogRow>
        <LogRow kind="note" :on="at(1, 3)">
          run 94b464ed-c65c-4bc2-bc0b-6048449545ba, origin runtime, completed
        </LogRow>
        <LogRow kind="event" :on="at(1, 5)">run run-wzgkr4hqpnezr36s completed</LogRow>
      </template>
      <template v-else>
        <LogRow status="200" :on="at(2, 1)">
          GET
          B/events?kinds=notebook%2Ccell%2Cdocument%2Cruntime%2Crun%2Cexecution%2Cvariable%2Cinput
        </LogRow>
        <LogRow kind="event" :on="at(2, 2)">18 records kept, ready c6b4ea6f-221</LogRow>
        <LogRow status="202" :on="at(2, 3)">
          POST B/runtime/execute <span class="hw-dim">once per read</span>
        </LogRow>
        <LogRow kind="event" :on="at(2, 5)">
          output envelope 286 B, decoded payload application/json, 34 B
        </LogRow>
        <LogRow kind="event" :on="at(2, 5)">output text/markdown, 175 B</LogRow>
        <LogRow kind="event" :on="at(2, 6)">the same 18 records, ready c6b4ea6f-257</LogRow>
      </template>
    </template>
  </LinkFigure>

  <div v-else class="hw-pair hw-lanes">
    <div class="hw-panel hw-stack">
      <div class="hw-side__label">
        Quickstart CLI <span class="hw-side__note">restore=False</span>
      </div>
      <RecordCard kind="variable" id="days" badge="1f8bcbdf · 1" :class="{ 'is-closed': at(3, 3) }">
        <SliderMark :value="30" />
      </RecordCard>
      <div class="hw-rows hw-mono">
        <span class="hw-rows__key">restoration</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 1) }">skipped</span>
        <span class="hw-rows__key">publication</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 2) }">committed</span>
        <span class="hw-rows__key">host</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 3) }">closed with its private copy</span>
      </div>
    </div>
    <div class="hw-panel hw-stack">
      <div class="hw-side__label">Live host with restore=True</div>
      <RecordCard kind="variable" id="days" fresh :badge="at(3, 4) ? '0d8b9ac0 · 2' : undefined">
        <SliderMark :value="at(3, 2) ? 7 : 30" />
      </RecordCard>
      <div class="hw-rows hw-mono">
        <span class="hw-rows__key">host</span>
        <span>a second run on a private copy</span>
        <span class="hw-rows__key">write</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 2) }">
          <span class="hw-nowrap">{"objectIds":["MJUe-0"],</span><wbr /><span class="hw-nowrap"
            >"values":[7]}</span
          >
        </span>
        <span class="hw-rows__key">answer</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 3) }">200 {"success":true}</span>
        <span class="hw-rows__key">restoration</span>
        <span class="hw-in" :class="{ 'is-on': at(3, 4) }">restored</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.hw-lanes .hw-rows {
  padding: 0 2px;
}

.is-closed {
  opacity: 0.45;
}
</style>
