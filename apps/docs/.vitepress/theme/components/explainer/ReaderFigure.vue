<script setup lang="ts">
import { computed } from "vue";

import { data as code } from "./snippets.data";
import CodeLines from "./CodeLines.vue";
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import Msg from "./Msg.vue";

const props = defineProps<FigureProps>();
const { at, during } = useBeats(props);

// The beat at which each line of the reader calls appears.
const reveals: ReadonlyArray<readonly [number, number]> = [
  [0, 1],
  [0, 3],
  [1, 1],
  [1, 3],
  [2, 1],
  [2, 3],
  [2, 4],
  [2, 6],
];
const shown = computed(() => reveals.filter(([state, tick]) => at(state, tick)).length);
const focus = computed(
  () =>
    [
      [0, 1],
      [2, 3],
      [4, 5, 6, 7],
    ][props.state],
);
</script>

<template>
  <div class="hw-stack hw-stack--loose">
    <div class="hw-file">
      <div class="hw-file__name">
        Browser <span class="hw-dim">calls to @marimo-team/marimo-export</span>
      </div>
      <CodeLines numbers :lines="code.reader" :shown="shown" :focus="focus" />
    </div>

    <div>
      <div class="hw-ends">
        <span><span class="hw-label">Browser</span> reader</span>
        <span><span class="hw-label">Static files</span> 127.0.0.1:54624</span>
      </div>
      <div class="hw-exchange">
        <template v-if="state === 0">
          <Msg status="200 · 981 B" :on="at(0, 1)" :moving="during(0, 1)" :answered="at(0, 2)">
            GET /recording/recording.json
            <template #note>
              <span class="hw-in" :class="{ 'is-on': at(0, 2) }">
                manifest validated <span class="hw-check is-on" aria-hidden="true">✓</span>
              </span>
            </template>
          </Msg>
        </template>
        <template v-else-if="state === 1">
          <Msg status="200 · 7489 B" :on="at(1, 1)" :moving="during(1, 1)" :answered="at(1, 2)">
            GET /recording/states/<span class="hw-e" data-s="monthly">20cf08b9d5d3</span>….json
            <template #note>
              by alias
              <span class="hw-in" :class="{ 'is-on': at(1, 2) }">
                · byte length <span class="hw-check is-on" aria-hidden="true">✓</span> SHA-256
                <span class="hw-check is-on" aria-hidden="true">✓</span> match the manifest
              </span>
            </template>
          </Msg>
          <Msg status="200 · 7489 B" :on="at(1, 4)" :moving="during(1, 4)">
            GET /recording/states/<span class="hw-e" data-s="monthly">20cf08b9d5d3</span>….json
            <template #note>
              by input vector
              <span class="hw-e" data-e="days" data-s="monthly">{"days":30}</span>, checked the same
              way
            </template>
          </Msg>
        </template>
        <template v-else>
          <Msg status="200 · 34 B" :on="at(2, 1)" :moving="during(2, 1)" :answered="at(2, 2)">
            GET /recording/media/<span class="hw-e" data-e="summary" data-s="monthly"
              >6c2c651db6d5</span
            >…
            <template #note>
              <span class="hw-in" :class="{ 'is-on': at(2, 2) }">
                byte length <span class="hw-check is-on" aria-hidden="true">✓</span> SHA-256
                <span class="hw-check is-on" aria-hidden="true">✓</span> match the state document
              </span>
            </template>
          </Msg>
          <Msg status="200 · 175 B" :on="at(2, 4)" :moving="during(2, 4)" :answered="at(2, 5)">
            GET /recording/media/<span class="hw-e" data-e="report" data-s="monthly"
              >6ed7e61c366c</span
            >…
            <template #note>
              <span class="hw-in" :class="{ 'is-on': at(2, 5) }">
                byte length <span class="hw-check is-on" aria-hidden="true">✓</span> SHA-256
                <span class="hw-check is-on" aria-hidden="true">✓</span> match the state document
              </span>
            </template>
          </Msg>
        </template>
      </div>
    </div>

    <div class="hw-app" :class="{ 'hw-later': state < 2 }">
      <div class="hw-app__bar">
        <span><span class="hw-label">Application</span> decoded in the browser</span>
        <span class="hw-app__tabs" aria-hidden="true">
          <span>Weekly</span>
          <span class="is-selected">Monthly</span>
        </span>
      </div>
      <div class="hw-pair">
        <div
          class="hw-app__pane hw-eb hw-in"
          data-e="summary"
          data-s="monthly"
          :class="{ 'is-on': at(2, 3) }"
        >
          <span class="hw-dim">json()</span>
          <span class="hw-app__metric"><b>30</b> days</span>
          <span>Last 30 days</span>
        </div>
        <div
          class="hw-app__pane hw-eb hw-in"
          data-e="report"
          data-s="monthly"
          :class="{ 'is-on': at(2, 6) }"
        >
          <span class="hw-dim">text(), parsed as HTML</span>
          <div class="hw-mo-md">
            <p class="hw-mo-md__heading">Last 30 days</p>
            <p>Selected window: <strong>30 days</strong></p>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
