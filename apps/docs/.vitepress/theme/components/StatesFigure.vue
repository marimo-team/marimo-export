<script setup lang="ts">
import { computed, ref, useId } from "vue";

const matrixDomain = [7, 14, 30];

const baseline = ref(7);
const monthly = ref(true);
const matrix = ref([...matrixDomain]);
const sliderId = useId();

interface RecordedState {
  readonly days: number;
  readonly names: ReadonlyArray<string>;
}

// The same steps as `StateSpace._create` in `marimo_export/spec.py` and
// `StateDriver.prepare` in `marimo_export/recorder/_states.py`: matrix rows
// take names by position, rows are read in name order, a row takes its missing
// inputs from the baseline, and rows with the same input vector share a state.
const rows = computed(() => {
  const declared = new Map<string, number | undefined>([["weekly", undefined]]);
  if (monthly.value) {
    declared.set("monthly", 30);
  }
  const values = matrixDomain.filter((value) => matrix.value.includes(value));
  for (const [index, value] of values.entries()) {
    declared.set(`matrix-${String(index).padStart(6, "0")}`, value);
  }
  return declared;
});

const states = computed(() => {
  const byVector = new Map<number, Array<string>>();
  for (const name of [...rows.value.keys()].sort()) {
    const days = rows.value.get(name) ?? baseline.value;
    byVector.set(days, [...(byVector.get(days) ?? []), name]);
  }
  return [...byVector].map(([days, names]): RecordedState => ({ days, names }));
});

const valid = computed(() => matrix.value.length > 0);
const summary = computed(() => {
  const count = states.value.length;
  return `${rows.value.size} rows record ${count} ${count === 1 ? "state" : "states"}`;
});
</script>

<template>
  <figure class="docs-figure states-figure">
    <div class="docs-figure__section states-figure__baseline">
      <label :for="sliderId">
        <code>days</code> when recording starts
        <span class="states-figure__hint">(the baseline)</span>
      </label>
      <input :id="sliderId" v-model.number="baseline" type="range" min="1" max="30" step="1" />
      <output :for="sliderId">{{ baseline }}</output>
    </div>

    <div class="states-figure__panes">
      <div class="docs-figure__section">
        <p class="docs-figure__label">Recording plan</p>
        <div class="docs-figure__code states-figure__plan" role="group" aria-label="Recording plan">
          <div>default_state: weekly</div>
          <div>states:</div>
          <div class="states-figure__row">
            weekly: {}
            <span class="states-figure__comment"># days stays {{ baseline }}</span>
          </div>
          <label class="states-figure__toggle" :class="{ 'is-off': !monthly }">
            <input v-model="monthly" type="checkbox" aria-label="State row monthly" />
            <span>monthly: { days: 30 }</span>
          </label>
          <div>matrix:</div>
          <div class="states-figure__row">
            <span>days: [</span>
            <label
              v-for="value in matrixDomain"
              :key="value"
              class="states-figure__value"
              :class="{ 'is-off': !matrix.includes(value) }"
            >
              <input
                v-model="matrix"
                type="checkbox"
                :value="value"
                :aria-label="`Matrix value ${value}`"
              />
              <span>{{ value }}</span>
            </label>
            <span>]</span>
          </div>
        </div>
      </div>

      <div class="docs-figure__section states-figure__result">
        <p class="docs-figure__label" aria-live="polite">
          {{ valid ? summary : "The plan is rejected" }}
        </p>
        <table v-if="valid">
          <thead>
            <tr>
              <th scope="col">Names</th>
              <th scope="col">Input vector</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="state in states" :key="state.days">
              <td>
                <span v-for="name in state.names" :key="name" class="states-figure__name">
                  <code>{{ name }}</code>
                  <span v-if="name === 'weekly'" class="states-figure__hint">default</span>
                </span>
              </td>
              <td>
                <code>{"days": {{ state.days }}}</code>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="docs-figure__code states-figure__error">
          error: state space.matrix.days: must contain at least one value
        </p>
      </div>
    </div>

    <figcaption>
      Move the slider or clear a checkbox to see which states this plan records and which names
      share one.
    </figcaption>
  </figure>
</template>

<style scoped>
.states-figure__baseline {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) 2ch;
  gap: 6px 14px;
  align-items: center;
}

.states-figure__baseline input {
  width: 100%;
  min-width: 0;
  accent-color: var(--vp-c-brand-1);
}

.states-figure__baseline output {
  font-family: var(--vp-font-family-mono);
  font-size: 13px;
  text-align: right;
}

.states-figure__hint,
.states-figure__comment {
  color: var(--vp-c-text-2);
}

.states-figure__hint {
  font-family: var(--vp-font-family-base);
  font-size: 12px;
}

.states-figure__panes {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  border-top: 1px solid var(--vp-c-divider);
}

.states-figure__panes > .docs-figure__section + .docs-figure__section {
  border-top: 0;
  border-left: 1px solid var(--vp-c-divider);
}

.states-figure__plan {
  white-space: normal;
}

.states-figure__row {
  padding-left: 2ch;
}

.states-figure__plan label {
  cursor: pointer;
  touch-action: manipulation;
}

.states-figure__toggle {
  display: block;
}

/* A checkbox and its margin fill the two-character indent of a YAML row. */
.states-figure__plan input {
  width: 12px;
  height: 12px;
  margin: 0 calc(2ch - 12px) 0 0;
  vertical-align: -1px;
  accent-color: var(--vp-c-brand-1);
}

.states-figure__value input {
  margin-right: 4px;
}

.states-figure__value + .states-figure__value::before {
  content: ", ";
}

.states-figure__plan label.is-off span {
  color: var(--vp-c-text-3);
  text-decoration: line-through;
}

.states-figure__name {
  display: block;
}

.states-figure__result table {
  display: table;
  width: 100%;
  margin: 0;
}

.states-figure__result td {
  font-size: 13px;
  line-height: 1.7;
}

.states-figure__result tr:last-child td {
  border-bottom: 0;
}

.states-figure__error {
  margin: 0;
  color: var(--vp-c-danger-1);
}

/* Touch controls take a 40px target. Rows indent by three characters there,
   which a larger checkbox and its margin fill. */
@media (max-width: 639px), (pointer: coarse) {
  .states-figure__baseline input {
    height: 40px;
  }

  .states-figure__row {
    padding-left: 3ch;
  }

  .states-figure__toggle {
    display: flex;
    align-items: center;
    min-height: 40px;
  }

  .states-figure__plan input {
    flex: none;
    width: 16px;
    height: 16px;
    margin-right: calc(3ch - 16px);
  }

  .states-figure__row:has(.states-figure__value) {
    display: flex;
    flex-wrap: wrap;
    gap: 0 1ch;
    align-items: center;
  }

  .states-figure__value {
    display: inline-flex;
    align-items: center;
    min-width: 40px;
    min-height: 40px;
  }

  .states-figure__value + .states-figure__value::before {
    content: none;
  }

  .states-figure__value:not(:last-of-type)::after {
    content: ",";
  }
}

@media (max-width: 639px) {
  .states-figure__baseline {
    grid-template-columns: minmax(0, 1fr) 2ch;
  }

  .states-figure__baseline label {
    grid-column: 1 / -1;
  }

  .states-figure__panes {
    grid-template-columns: minmax(0, 1fr);
  }

  .states-figure__panes > .docs-figure__section + .docs-figure__section {
    border-top: 1px solid var(--vp-c-divider);
    border-left: 0;
  }
}
</style>
