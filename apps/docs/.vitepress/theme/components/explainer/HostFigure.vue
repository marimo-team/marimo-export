<script setup lang="ts">
import { computed } from "vue";

import { useBeats } from "./context";
import type { FigureProps } from "./context";
import Lanes from "./Lanes.vue";
import Msg from "./Msg.vue";
import RecordCard from "./RecordCard.vue";

const props = defineProps<FigureProps>();
const { at, during } = useBeats(props);

const hostRun = computed(() => {
  if (at(3, 7)) {
    return "completed";
  }
  return at(3, 5) ? "running" : "queued";
});
const clientRun = computed(() => {
  if (at(3, 8)) {
    return "completed";
  }
  return at(3, 6) ? "running" : "queued";
});
</script>

<template>
  <Lanes
    left="Client"
    left-name="marimo-export"
    right="Host"
    right-name="marimo"
    :right-note="state <= 1 ? 'pid 72725' : undefined"
  >
    <template #left>
      <template v-if="state <= 1">
        <RecordCard kind="host" name="marimo" ghost="no records yet" :on="at(1, 2)" />
        <RecordCard kind="project" name="proj-3g6y48340pf62rvk" ghost="" :on="at(1, 3)" />
        <RecordCard kind="notebook" name="nb-nbh8tkby5vbkvbke" ghost="" :on="at(1, 4)">
          report.py
        </RecordCard>
      </template>
      <template v-else-if="state === 2">
        <RecordCard kind="notebook" name="nb-nbh8tkby5vbkvbke">report.py</RecordCard>
        <RecordCard
          kind="runtime"
          name="rt-5d8k3s1jna8qbjs1"
          ghost="no runtime yet"
          fresh
          :badge="at(2, 5) ? 'ready' : 'starting'"
          :on="at(2, 2)"
        >
          marimo_version {{ at(2, 5) ? "0.26.0" : "null" }}
        </RecordCard>
      </template>
      <RecordCard
        v-else-if="state === 3"
        kind="run"
        name="run-3zhafeftg0n2nb7v"
        ghost="no run yet"
        fresh
        :badge="clientRun"
        :on="at(3, 3)"
      >
        cells Hbol, MJUe, vblA, bkHC
        <span class="hw-in hw-line" :class="{ 'is-on': at(3, 8) }">outcome succeeded</span>
      </RecordCard>
      <template v-else>
        <RecordCard
          kind="variable"
          name="days"
          rev="1f8bcbdf · 0"
          e="days"
          s="weekly"
          ghost=""
          :on="at(4, 2)"
        >
          slider
        </RecordCard>
        <RecordCard
          kind="variable"
          name="summary"
          rev="e282c062 · 0"
          e="summary"
          s="weekly"
          ghost=""
          :on="at(4, 2)"
        >
          dict <span class="hw-dim">{'days': 7, 'label': 'Last 7 days'}</span>
        </RecordCard>
        <RecordCard
          kind="variable"
          name="report"
          rev="48040621 · 0"
          e="report"
          s="weekly"
          ghost=""
          :on="at(4, 2)"
        >
          _md <span class="hw-dim">&lt;span class="markdown prose dark:prose-invert cont</span>
        </RecordCard>
      </template>
    </template>

    <template #right>
      <template v-if="state <= 1">
        <RecordCard kind="host" name="marimo" :on="at(0, 1)" />
        <RecordCard kind="project" name="proj-3g6y48340pf62rvk" :on="at(0, 1)" />
        <RecordCard kind="notebook" name="nb-nbh8tkby5vbkvbke" :on="at(0, 1)">
          report.py
        </RecordCard>
      </template>
      <template v-else-if="state === 2">
        <RecordCard kind="notebook" name="nb-nbh8tkby5vbkvbke">report.py</RecordCard>
        <RecordCard
          kind="runtime"
          name="rt-5d8k3s1jna8qbjs1"
          ghost=""
          fresh
          :badge="at(2, 3) ? 'ready' : 'starting'"
          :on="at(2, 2)"
        >
          marimo_version {{ at(2, 3) ? "0.26.0" : "null" }}
        </RecordCard>
      </template>
      <RecordCard
        v-else-if="state === 3"
        kind="run"
        name="run-3zhafeftg0n2nb7v"
        ghost=""
        fresh
        :badge="hostRun"
        :on="at(3, 3)"
      >
        cells Hbol, MJUe, vblA, bkHC
        <span class="hw-in hw-line" :class="{ 'is-on': at(3, 7) }">outcome succeeded</span>
      </RecordCard>
      <template v-else>
        <RecordCard kind="variable" name="days" rev="1f8bcbdf · 0" e="days" s="weekly">
          slider
        </RecordCard>
        <RecordCard kind="variable" name="summary" rev="e282c062 · 0" e="summary" s="weekly">
          dict <span class="hw-dim">{'days': 7, 'label': 'Last 7 days'}</span>
        </RecordCard>
        <RecordCard kind="variable" name="report" rev="48040621 · 0" e="report" s="weekly">
          _md <span class="hw-dim">&lt;span class="markdown prose dark:prose-invert cont</span>
        </RecordCard>
      </template>
    </template>

    <template v-if="state === 0">
      <dl class="hw-facts hw-in" :class="{ 'is-on': at(0, 2) }">
        <div>
          <dt>process</dt>
          <dd>marimo edit, on a private copy of the notebook folder</dd>
        </div>
        <div>
          <dt>API base</dt>
          <dd>http://127.0.0.1:54248/api/marimo/v1</dd>
        </div>
      </dl>
    </template>
    <template v-else-if="state === 1">
      <Msg status="200" :on="at(1, 1)" :moving="during(1, 1)">
        GET /api/marimo/v1/events?kinds=host%2Cproject%2Cnotebook
        <template #note>selects the host, project, and notebook records</template>
      </Msg>
      <Msg dir="in" event :on="at(1, 2)" :moving="during(1, 2)">host</Msg>
      <Msg dir="in" event :on="at(1, 3)" :moving="during(1, 3)">
        project proj-3g6y48340pf62rvk
      </Msg>
      <Msg dir="in" event :on="at(1, 4)" :moving="during(1, 4)"> notebook nb-nbh8tkby5vbkvbke </Msg>
      <Msg dir="in" event :on="at(1, 5)" :moving="during(1, 5)">
        ready {}
        <template #note>cursor c6b4ea6f-2</template>
      </Msg>
    </template>
    <template v-else-if="state === 2">
      <Msg status="202" :on="at(2, 1)" :moving="during(2, 1)" :answered="at(2, 2)">
        PUT B/runtime
        <template #note>the response carries the runtime record in state starting</template>
      </Msg>
      <Msg status="200" :on="at(2, 3)" :moving="during(2, 3)" :answered="at(2, 4)">
        GET B/events?kinds=runtime
        <template #note>a new stream that selects the notebook's runtime record</template>
      </Msg>
      <Msg dir="in" event :on="at(2, 4)" :moving="during(2, 4)">
        runtime rt-5d8k3s1jna8qbjs1
        <template #note>status ready, marimo_version 0.26.0</template>
      </Msg>
    </template>
    <template v-else-if="state === 3">
      <Msg status="200" :on="at(3, 1)" :moving="during(3, 1)" :answered="at(3, 2)">
        GET B/events?kinds=run
        <template #note>opened before the command, so no run event is missed</template>
      </Msg>
      <Msg status="202" :on="at(3, 2)" :moving="during(3, 2)" :answered="at(3, 3)">
        POST B/runtime/runs
        <template #note>
          {"id":"Hbol","etag":"48d6363150d6281c"} and three more cells<br />
          Idempotency-Key <span class="hw-key">96cc7f5b…</span>
        </template>
      </Msg>
      <Msg dir="in" event :on="at(3, 4)" :moving="during(3, 4)">
        run queued
        <template #note>
          cursor c6b4ea6f-16, request_id <span class="hw-key">96cc7f5b…</span>
        </template>
      </Msg>
      <Msg dir="in" event :on="at(3, 6)" :moving="during(3, 6)">
        run running
        <template #note>cursor c6b4ea6f-27</template>
      </Msg>
      <Msg dir="in" event :on="at(3, 8)" :moving="during(3, 8)">
        run completed, outcome succeeded
        <template #note>cursor c6b4ea6f-57</template>
      </Msg>
    </template>
    <template v-else>
      <Msg status="200" :on="at(4, 1)" :moving="during(4, 1)">GET B/events?kinds=variable</Msg>
      <Msg dir="in" event :on="at(4, 2)" :moving="during(4, 2)">
        4 variable records
        <template #note>
          mo, <span class="hw-e" data-e="days">days</span>,
          <span class="hw-e" data-e="summary">summary</span>,
          <span class="hw-e" data-e="report">report</span>
        </template>
      </Msg>
      <Msg dir="in" event :on="at(4, 3)" :moving="during(4, 3)">
        ready {}
        <template #note>cursor c6b4ea6f-63</template>
      </Msg>
      <dl class="hw-facts hw-in" :class="{ 'is-on': at(4, 3) }">
        <div>
          <dt>variable id</dt>
          <dd>
            <span class="hw-e" data-e="summary" data-s="weekly">e282c062</span
            >-1f98-4b34-aaa3-0b2069b426b7-variable-summary
          </dd>
        </div>
      </dl>
    </template>
  </Lanes>
</template>
