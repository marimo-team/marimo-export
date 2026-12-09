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
  <Lanes v-if="state <= 2" left="Client" left-name="marimo-export" right="Host" right-name="marimo">
    <template #left>
      <div class="hw-sheet is-fresh">
        <div class="hw-rec__head">
          <span class="hw-rec__kind">state</span>
          <span class="hw-rec__name hw-e" data-s="monthly">monthly</span>
          <span :key="String(at(2, 7))" class="hw-badge">
            {{ at(2, 7) ? "staged" : "capturing" }}
          </span>
        </div>
        <dl class="hw-rows">
          <div class="hw-in" :class="{ 'is-on': at(0, 5) }">
            <dt>inputs</dt>
            <dd><span class="hw-e" data-e="days" data-s="monthly">{"days":30}</span></dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(1, 5), 'hw-later': state < 1 }">
            <dt>settled</dt>
            <dd>run-wzgkr4hqpnezr36s</dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 2), 'hw-later': state < 2 }">
            <dt>notebook</dt>
            <dd>
              <Snapshot s="monthly" :runs="2" :on="at(2, 2)" :checked="at(2, 6)" />
              <span class="hw-nowrap">18 records kept</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 5), 'hw-later': state < 2 }">
            <dt><span class="hw-e" data-e="summary" data-s="monthly">summary</span></dt>
            <dd>
              <span class="hw-e" data-e="summary" data-s="monthly">34 B · 6c2c651db6d5</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 5), 'hw-later': state < 2 }">
            <dt><span class="hw-e" data-e="report" data-s="monthly">report</span></dt>
            <dd>
              <span class="hw-e" data-e="report" data-s="monthly">175 B · 6ed7e61c366c</span>
            </dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 6), 'hw-later': state < 2 }">
            <dt>check</dt>
            <dd>unchanged <span class="hw-check is-on" aria-hidden="true">✓</span></dd>
          </div>
          <div class="hw-in" :class="{ 'is-on': at(2, 7), 'hw-later': state < 2 }">
            <dt>document</dt>
            <dd><span class="hw-e" data-s="monthly">7,489 B · 20cf08b9d5d3</span></dd>
          </div>
        </dl>
      </div>
    </template>

    <template #right>
      <RecordCard
        kind="variable"
        name="days"
        e="days"
        :s="at(1, 3) ? 'monthly' : 'weekly'"
        :rev="at(1, 3) ? '1f8bcbdf · 1' : '1f8bcbdf · 0'"
        :fresh="state <= 1"
      >
        <!-- The card is the variable record the client last read. The value
             and the revision change together when the next record arrives,
             after the editor has accepted the write. -->
        <MoSlider :value="at(1, 3) ? 30 : 7" />
        <span
          :key="String(at(1, 3))"
          class="hw-mo-value hw-e"
          data-e="days"
          :data-s="at(1, 3) ? 'monthly' : 'weekly'"
        >
          {{ at(1, 3) ? 30 : 7 }}
        </span>
        <span class="hw-mo-note hw-in" :class="{ 'is-on': at(0, 4) && !at(1, 3) }">
          write of <span class="hw-e" data-e="days" data-s="monthly">30</span> accepted
        </span>
      </RecordCard>
      <RecordCard
        kind="variable"
        name="summary"
        e="summary"
        :s="at(1, 3) ? 'monthly' : 'weekly'"
        :rev="at(1, 3) ? '48cb3e95 · 0' : 'e282c062 · 0'"
        :fresh="state === 1 && at(1, 3)"
      >
        dict
        <span :key="String(at(1, 3))" class="hw-dim hw-tick">{{
          at(1, 3) ? "{'days': 30, 'label': 'Last 30 days'}" : "{'days': 7, 'label': 'Last 7 days'}"
        }}</span>
      </RecordCard>
      <RecordCard
        kind="variable"
        name="report"
        e="report"
        :s="at(1, 3) ? 'monthly' : 'weekly'"
        :rev="at(1, 3) ? '4e478913 · 0' : '48040621 · 0'"
        :fresh="state === 1 && at(1, 3)"
      >
        _md <span class="hw-dim">&lt;span class="markdown prose dark:prose-invert cont</span>
      </RecordCard>
    </template>

    <template v-if="state === 0">
      <Msg status="401" :on="at(0, 1)" :moving="during(0, 1)" :answered="at(0, 2)">
        POST /api/kernel/set_ui_element_value
      </Msg>
      <Msg status="200" :on="at(0, 2)" :moving="during(0, 2)" :answered="at(0, 3)">
        GET /
        <template #note>the editor page, which carries its server token</template>
      </Msg>
      <Msg status="200" :on="at(0, 3)" :moving="during(0, 3)" :answered="at(0, 4)">
        POST /api/kernel/set_ui_element_value
        <template #note>
          <span class="hw-e" data-e="days" data-s="monthly"
            >{"objectIds":["MJUe-0"],"values":[30]}</span
          >
          <span class="hw-in" :class="{ 'is-on': at(0, 4) }"> answers {"success":true}</span>
        </template>
      </Msg>
    </template>
    <template v-else-if="state === 1">
      <Msg status="202" :on="at(1, 1)" :moving="during(1, 1)" :answered="at(1, 2)">
        POST B/runtime/execute
        <template #note>{"code":"pass"}, queued behind the reactive run</template>
      </Msg>
      <dl class="hw-facts hw-facts--far hw-in" :class="{ 'is-on': at(1, 3) }">
        <div>
          <dt>reactive run</dt>
          <dd>94b464ed-c65c-4bc2-bc0b-6048449545ba, origin runtime, completed</dd>
        </div>
      </dl>
      <Msg dir="in" event :on="at(1, 4)" :moving="during(1, 4)">
        run run-wzgkr4hqpnezr36s completed
        <template #note>outcome succeeded</template>
      </Msg>
    </template>
    <template v-else>
      <Msg status="200" :on="at(2, 1)" :moving="during(2, 1)">
        GET B/events
        <template #note>
          <span class="hw-in" :class="{ 'is-on': at(2, 2) }">
            30 events, 18 records kept after filtering scratch work, ready, cursor c6b4ea6f-221
          </span>
        </template>
      </Msg>
      <Msg status="202" :on="at(2, 3)" :moving="during(2, 3)" :answered="at(2, 4)">
        POST B/runtime/execute
        <template #note>once per named read</template>
      </Msg>
      <Msg dir="in" event :on="at(2, 4)" :moving="during(2, 4)">
        2 outputs
        <template #note>
          a 286 B envelope with
          <span class="hw-e" data-e="summary" data-s="monthly">34 B of application/json</span>, and
          <span class="hw-e" data-e="report" data-s="monthly">175 B of text/markdown</span>
        </template>
      </Msg>
      <Msg status="200" :on="at(2, 6)" :moving="during(2, 6)">
        GET B/events
        <template #note> 34 events, the same 18 records kept, ready, cursor c6b4ea6f-257 </template>
      </Msg>
    </template>
  </Lanes>

  <div v-else class="hw-pair hw-pair--stack">
    <section class="hw-lane hw-lane--far">
      <h4 class="hw-lane__title">
        <span class="hw-label">Quickstart CLI</span>
        <span class="hw-lane__name">restore=False</span>
      </h4>
      <RecordCard
        kind="variable"
        name="days"
        rev="1f8bcbdf · 1"
        e="days"
        s="monthly"
        :class="{ 'is-closed': at(3, 3) }"
      >
        <MoSlider :value="30" />
        <span class="hw-mo-value hw-e" data-e="days" data-s="monthly">30</span>
      </RecordCard>
      <dl class="hw-rows hw-rows--open">
        <div class="hw-in" :class="{ 'is-on': at(3, 1) }">
          <dt>restoration</dt>
          <dd>skipped</dd>
        </div>
        <div class="hw-in" :class="{ 'is-on': at(3, 2) }">
          <dt>publication</dt>
          <dd>committed</dd>
        </div>
        <div class="hw-in" :class="{ 'is-on': at(3, 3) }">
          <dt>host</dt>
          <dd>closed with its private copy</dd>
        </div>
      </dl>
    </section>
    <section class="hw-lane hw-lane--far">
      <h4 class="hw-lane__title">
        <span class="hw-label">A second run</span>
        <span class="hw-lane__name">restore=True</span>
      </h4>
      <RecordCard
        kind="variable"
        name="days"
        e="days"
        fresh
        :s="at(3, 4) ? 'weekly' : 'monthly'"
        :rev="at(3, 4) ? '0d8b9ac0 · 2' : undefined"
      >
        <MoSlider :value="at(3, 4) ? 7 : 30" />
        <span
          :key="String(at(3, 4))"
          class="hw-mo-value hw-e"
          data-e="days"
          :data-s="at(3, 4) ? 'weekly' : 'monthly'"
        >
          {{ at(3, 4) ? 7 : 30 }}
        </span>
      </RecordCard>
      <dl class="hw-rows hw-rows--open">
        <div>
          <dt>host</dt>
          <dd>live, on a private copy</dd>
        </div>
        <div class="hw-in" :class="{ 'is-on': at(3, 2) }">
          <dt>write</dt>
          <dd>
            <span class="hw-e" data-e="days" data-s="weekly"
              ><span class="hw-nowrap">{"objectIds":["MJUe-0"],</span><wbr /><span class="hw-nowrap"
                >"values":[7]}</span
              ></span
            >
          </dd>
        </div>
        <div class="hw-in" :class="{ 'is-on': at(3, 3) }">
          <dt>answer</dt>
          <dd>200 {"success":true}</dd>
        </div>
        <div class="hw-in" :class="{ 'is-on': at(3, 4) }">
          <dt>restoration</dt>
          <dd>restored</dd>
        </div>
      </dl>
    </section>
  </div>
</template>
