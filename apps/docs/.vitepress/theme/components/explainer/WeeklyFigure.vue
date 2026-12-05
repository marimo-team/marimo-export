<script setup lang="ts">
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import Lanes from "./Lanes.vue";
import MoSlider from "./MoSlider.vue";
import Msg from "./Msg.vue";
import RecordCard from "./RecordCard.vue";
import Snapshot from "./Snapshot.vue";

const props = defineProps<FigureProps>();
const { at, during } = useBeats(props);
</script>

<template>
  <Lanes left="Client" left-name="marimo-export" right="Host" right-name="marimo">
    <template #left>
      <div class="hw-sheet is-fresh">
        <div class="hw-rec__head">
          <span class="hw-rec__kind">state</span>
          <span class="hw-rec__name hw-e" data-s="weekly">weekly</span>
          <span :key="String(at(3, 4))" class="hw-badge">
            {{ at(3, 4) ? "staged" : "capturing" }}
          </span>
        </div>
        <dl class="hw-rows">
          <div class="hw-in" :class="{ 'is-on': at(0, 4) }">
            <dt>inputs</dt>
            <dd>
              <span class="hw-e" data-e="days" data-s="weekly">{"days":7}</span>
              <span class="hw-dim"> baseline</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(1, 2), 'hw-later': state < 1 }">
            <dt>notebook</dt>
            <dd>
              <Snapshot s="weekly" :on="at(1, 2)" :checked="at(3, 2)" />
              <span class="hw-nowrap">17 records kept</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 4), 'hw-later': state < 2 }">
            <dt><span class="hw-e" data-e="summary" data-s="weekly">summary</span></dt>
            <dd>
              <span class="hw-e" data-e="summary" data-s="weekly">32 B · b6054216cad7</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 8), 'hw-later': state < 2 }">
            <dt><span class="hw-e" data-e="report" data-s="weekly">report</span></dt>
            <dd>
              <span class="hw-e" data-e="report" data-s="weekly">172 B · 62d4a3e0b52a</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(3, 3), 'hw-later': state < 3 }">
            <dt>check</dt>
            <dd>unchanged <span class="hw-check is-on" aria-hidden="true">✓</span></dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(3, 4), 'hw-later': state < 3 }">
            <dt>document</dt>
            <dd><span class="hw-e" data-s="weekly">7,077 B · 3660c7f1c3b0</span></dd>
          </div>
        </dl>
      </div>
    </template>

    <template #right>
      <RecordCard
        kind="variable"
        name="days"
        rev="1f8bcbdf · 0"
        e="days"
        s="weekly"
        :fresh="state === 0"
      >
        <MoSlider :value="7" />
        <span class="hw-mo-value hw-e" data-e="days" data-s="weekly">7</span>
      </RecordCard>
      <RecordCard
        kind="variable"
        name="summary"
        rev="e282c062 · 0"
        e="summary"
        s="weekly"
        :fresh="state === 2 && !at(2, 5)"
      >
        dict <span class="hw-dim">{'days': 7, 'label': 'Last 7 days'}</span>
      </RecordCard>
      <RecordCard
        kind="variable"
        name="report"
        rev="48040621 · 0"
        e="report"
        s="weekly"
        :fresh="state === 2 && at(2, 5)"
      >
        _md <span class="hw-dim">&lt;span class="markdown prose dark:prose-invert cont</span>
      </RecordCard>
    </template>

    <template v-if="state === 0">
      <Msg status="202" :on="at(0, 1)" :moving="during(0, 1)" :answered="at(0, 2)">
        POST B/runtime/execute
        <template #note>
          read <span class="hw-e" data-e="days" data-s="weekly">days.value</span>, accept
          application/json
        </template>
      </Msg>
      <Msg dir="in" event :on="at(0, 3)" :moving="during(0, 3)">
        output
        <template #note>
          a 241 B envelope whose payload decodes to 1 B of application/json:
          <span class="hw-e" data-e="days" data-s="weekly">7</span>
        </template>
      </Msg>
    </template>
    <template v-else-if="state === 1 || state === 3">
      <Msg status="200" :on="at(state, 1)" :moving="during(state, 1)">
        GET B/events
        <template #note>
          kinds notebook, cell, document, runtime, run, execution, variable, input
        </template>
      </Msg>
      <Msg v-if="state === 1" dir="in" event :on="at(1, 2)" :moving="during(1, 2)">
        21 events
        <template #note>
          17 records kept after filtering scratch work<br />
          the last is ready, cursor c6b4ea6f-101
        </template>
      </Msg>
      <Msg v-else dir="in" event :on="at(3, 2)" :moving="during(3, 2)">
        25 events
        <template #note>
          the same 17 records kept after filtering scratch work<br />
          the last is ready, cursor c6b4ea6f-137
        </template>
      </Msg>
    </template>
    <template v-else>
      <Msg status="202" :on="at(2, 1)" :moving="during(2, 1)" :answered="at(2, 2)">
        POST B/runtime/execute
        <template #note>
          read <span class="hw-e" data-e="summary" data-s="weekly">summary</span>, accept
          application/json
        </template>
      </Msg>
      <Msg dir="in" event :on="at(2, 3)" :moving="during(2, 3)">
        output
        <template #note>
          a 282 B envelope whose payload decodes to
          <span class="hw-e" data-e="summary" data-s="weekly">32 B of application/json</span>
        </template>
      </Msg>
      <Msg status="202" :on="at(2, 5)" :moving="during(2, 5)" :answered="at(2, 6)">
        POST B/runtime/execute
        <template #note>
          read <span class="hw-e" data-e="report" data-s="weekly">report</span>, accept []
        </template>
      </Msg>
      <Msg dir="in" event :on="at(2, 7)" :moving="during(2, 7)">
        output
        <template #note>
          <span class="hw-e" data-e="report" data-s="weekly">172 B of text/markdown</span>
        </template>
      </Msg>
      <dl class="hw-facts hw-in" :class="{ 'is-on': at(2, 8) }">
        <div>
          <dt>revisions</dt>
          <dd>
            <span class="hw-e" data-e="summary" data-s="weekly">e282c062 · 0</span> and
            <span class="hw-e" data-e="report" data-s="weekly">48040621 · 0</span> match the
            snapshot
          </dd>
        </div>
      </dl>
    </template>
  </Lanes>
</template>
