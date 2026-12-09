<script setup lang="ts">
import { computed } from "vue";

import { data as code } from "./snippets.data";
import CodeLines from "./CodeLines.vue";
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import MoSlider from "./MoSlider.vue";
import NotebookCell from "./NotebookCell.vue";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);

const cellIds = ["MJUe", "vblA", "bkHC"];
// While the animation plays, the cell under discussion stays at full strength.
const spot = computed(() => (props.state === 0 ? cellIds[props.tick - 1] : undefined));
const dim = (id: string): boolean => spot.value !== undefined && spot.value !== id;
const planFocus = computed(() => (props.state === 1 ? [0, 1, 2, 3, 4] : [5, 7, 8, 9]));
</script>

<template>
  <div v-if="state === 0" class="hw-nb">
    <div class="hw-nb__file">report.py</div>
    <div class="hw-nb__row">
      <div class="hw-nb__rail" />
      <NotebookCell id="Hbol" :lines="code.cells.Hbol" :dim="dim('Hbol')" />
    </div>
    <div class="hw-nb__row">
      <div class="hw-nb__rail" aria-hidden="true">
        <span class="hw-dep hw-dep--start" data-e="days" :class="{ 'is-on': at(0, 1) }" />
      </div>
      <NotebookCell
        id="MJUe"
        e="days"
        :lines="code.cells.MJUe"
        :dim="dim('MJUe')"
        :running="spot === 'MJUe'"
      >
        <MoSlider label="Days" :value="7" />
        <span class="hw-cell__note">
          <span class="hw-e" data-e="days">days.value</span> is
          <span class="hw-e" data-e="days">7</span>
        </span>
      </NotebookCell>
    </div>
    <div class="hw-nb__row">
      <div class="hw-nb__rail" aria-hidden="true">
        <span class="hw-dep hw-dep--tap" data-e="days" :class="{ 'is-on': at(0, 2) }" />
        <span
          class="hw-dep hw-dep--start hw-dep--second"
          data-e="summary"
          :class="{ 'is-on': at(0, 2) }"
        />
      </div>
      <NotebookCell
        id="vblA"
        e="summary"
        :lines="code.cells.vblA"
        :dim="dim('vblA')"
        :running="spot === 'vblA'"
      >
        <pre class="hw-mo-json">{
  <span class="hw-mo-key">"days"</span>: <span class="hw-mo-num">7</span>,
  <span class="hw-mo-key">"label"</span>: <span class="hw-mo-str">"Last 7 days"</span>
}</pre>
      </NotebookCell>
    </div>
    <div class="hw-nb__row">
      <div class="hw-nb__rail" aria-hidden="true">
        <span class="hw-dep hw-dep--end" data-e="days" :class="{ 'is-on': at(0, 3) }" />
        <span
          class="hw-dep hw-dep--end hw-dep--second"
          data-e="summary"
          :class="{ 'is-on': at(0, 3) }"
        />
      </div>
      <NotebookCell
        id="bkHC"
        e="report"
        :lines="code.cells.bkHC"
        :dim="dim('bkHC')"
        :running="spot === 'bkHC'"
      >
        <div class="hw-mo-md">
          <p class="hw-mo-md__heading">Last 7 days</p>
          <p>Selected window: <strong>7 days</strong></p>
        </div>
      </NotebookCell>
    </div>
  </div>

  <div v-else class="hw-stack hw-stack--loose">
    <div class="hw-file">
      <div class="hw-file__name">report.plan.yaml</div>
      <CodeLines numbers :lines="code.plan" :focus="planFocus" />
    </div>

    <div class="hw-space">
      <div class="hw-space__title">
        <span class="hw-label">State space</span>
        <span>one input, <span class="hw-e" data-e="days">days</span>, from 1 to 30</span>
      </div>
      <div class="hw-axis" data-e="days" aria-hidden="true">
        <span class="hw-axis__end">1</span>
        <span class="hw-axis__track">
          <span
            class="hw-axis__pin"
            :class="{ 'is-on': at(1, 1) }"
            data-e="days"
            data-s="weekly"
            style="left: 20.69%"
          >
            <span class="hw-axis__flag"><b>weekly</b> 7</span>
          </span>
          <span
            class="hw-axis__pin hw-axis__pin--last"
            :class="{ 'is-on': at(1, 2) }"
            data-e="days"
            data-s="monthly"
            style="left: 100%"
          >
            <span class="hw-axis__flag"><b>monthly</b> 30</span>
          </span>
        </span>
        <span class="hw-axis__end">30</span>
      </div>
      <table class="hw-table">
        <thead>
          <tr>
            <th scope="col">State</th>
            <th scope="col">Input vector</th>
            <th scope="col"><span class="hw-e" data-e="summary">summary</span></th>
            <th scope="col"><span class="hw-e" data-e="report">report</span></th>
          </tr>
        </thead>
        <tbody>
          <tr class="hw-in" :class="{ 'is-on': at(1, 1) }">
            <th scope="row">
              <span class="hw-e" data-s="weekly">weekly</span>
              <span class="hw-badge">default</span>
            </th>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(1, 3) }">
                <span class="hw-e" data-e="days" data-s="weekly">{"days":7}</span>
                <span class="hw-dim"> baseline</span>
              </span>
            </td>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(2, 1) }">application/json</span>
            </td>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(2, 2) }">display form</span>
            </td>
          </tr>
          <tr class="hw-in" :class="{ 'is-on': at(1, 2) }">
            <th scope="row"><span class="hw-e" data-s="monthly">monthly</span></th>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(1, 3) }">
                <span class="hw-e" data-e="days" data-s="monthly">{"days":30}</span>
              </span>
            </td>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(2, 1) }">application/json</span>
            </td>
            <td>
              <span class="hw-in" :class="{ 'is-on': at(2, 2) }">display form</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
