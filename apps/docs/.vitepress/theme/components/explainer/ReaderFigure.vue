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

const moving = computed(() => during(0, 1) || during(1, 1) || during(2, 1) || during(2, 4));
</script>

<template>
  <LinkFigure
    wide-left
    left="Browser"
    left-note="reader"
    right="Static files"
    right-note="127.0.0.1:54624"
  >
    <template #left>
      <RecordCard stacked kind="await" id="openRecording(base)" :on="at(0, 3)" :fresh="state === 0">
        defaultState "weekly"
      </RecordCard>
      <RecordCard
        stacked
        kind="await"
        id='recording.state("monthly")'
        :class="{ 'hw-later': state < 1 }"
        :on="at(1, 3)"
        :fresh="state === 1"
      >
        inputs {"days":30}
      </RecordCard>
      <RecordCard
        stacked
        kind="await"
        id='monthly.read("summary")'
        :class="{ 'hw-later': state < 2 }"
        :on="at(2, 3)"
        :fresh="state === 2"
      >
        <span class="hw-dim">json()</span> {"days":30,"label":"Last 30 days"}
      </RecordCard>
      <RecordCard
        stacked
        kind="await"
        id='monthly.read("report")'
        :class="{ 'hw-later': state < 2 }"
        :on="at(2, 6)"
        :fresh="state === 2"
      >
        <span class="hw-dim">text()</span> … &lt;h2 id="last-30-days"&gt;Last 30 days&lt;/h2&gt; …
      </RecordCard>
    </template>

    <template #wires>
      <Wire kind="command" label="GET, over HTTP" pill="GET" :moving="moving" />
    </template>

    <template #right>
      <RecordCard
        stacked
        kind="manifest"
        id="recording.json"
        :fresh="state === 0 && at(0, 2)"
        checkable
        check="validated"
        :checked="at(0, 3)"
      />
      <RecordCard
        stacked
        kind="state"
        id="20cf08b9d5d3….json"
        badge="7489 B"
        :fresh="state === 1 && at(1, 2)"
        checkable
        :checked="at(1, 3)"
      />
      <RecordCard
        stacked
        kind="media"
        id="6c2c651db6d5…"
        badge="34 B"
        :fresh="state === 2 && at(2, 2) && !at(2, 5)"
        checkable
        :checked="at(2, 3)"
      />
      <RecordCard
        stacked
        kind="media"
        id="6ed7e61c366c…"
        badge="175 B"
        :fresh="at(2, 5)"
        checkable
        :checked="at(2, 6)"
      />
    </template>

    <template #log>
      <template v-if="state === 0">
        <LogRow status="200, 981 B" :on="at(0, 2)">GET /recording/recording.json</LogRow>
        <LogRow kind="note" :on="at(0, 3)">manifest validated</LogRow>
      </template>
      <template v-else-if="state === 1">
        <LogRow status="200, 7489 B" :on="at(1, 2)">
          GET /recording/states/20cf08b9d5d3….json <span class="hw-dim">by alias</span>
        </LogRow>
        <LogRow status="200, 7489 B" :on="at(1, 3)">
          GET /recording/states/20cf08b9d5d3….json <span class="hw-dim">by input vector</span>
        </LogRow>
        <LogRow kind="note" :on="at(1, 3)">
          byte length and SHA-256 match the manifest each time
        </LogRow>
      </template>
      <template v-else>
        <LogRow status="200, 34 B" :on="at(2, 2)">GET /recording/media/6c2c651db6d5…</LogRow>
        <LogRow status="200, 175 B" :on="at(2, 5)">GET /recording/media/6ed7e61c366c…</LogRow>
        <LogRow kind="note" :on="at(2, 6)">
          byte length and SHA-256 match the state document
        </LogRow>
      </template>
    </template>
  </LinkFigure>
</template>
