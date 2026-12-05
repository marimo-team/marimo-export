<script setup lang="ts">
import { computed, ref, useId } from "vue";

import { acceptChoices, readVariables } from "./reads";

const variableIndex = ref(0);
const acceptIndex = ref(0);
const group = useId();

const variable = computed(() => readVariables[variableIndex.value] ?? readVariables[0]);
const choice = computed(() => acceptChoices[acceptIndex.value] ?? acceptChoices[0]);
const outcome = computed(() => variable.value?.outcomes[acceptIndex.value]);
const planLine = computed(() => {
  const name = variable.value?.name ?? "";
  const accept = choice.value.accept.length > 0 ? `, accept: [${choice.value.accept[0]}]` : "";
  return `${name}: { variable: ${name}${accept} }`;
});
</script>

<template>
  <figure class="docs-figure read-figure">
    <div class="docs-figure__section read-figure__controls">
      <fieldset>
        <legend class="docs-figure__label">Variable</legend>
        <label v-for="(item, index) in readVariables" :key="item.name">
          <input v-model="variableIndex" type="radio" :name="`${group}-variable`" :value="index" />
          <code>{{ item.name }}</code>
        </label>
      </fieldset>
      <fieldset>
        <legend class="docs-figure__label"><code>accept</code></legend>
        <label v-for="(item, index) in acceptChoices" :key="item.label">
          <input v-model="acceptIndex" type="radio" :name="`${group}-accept`" :value="index" />
          <code v-if="item.accept.length > 0">{{ item.label }}</code>
          <span v-else>{{ item.label }}</span>
        </label>
      </fieldset>
    </div>

    <div class="docs-figure__section">
      <p class="docs-figure__label">Notebook</p>
      <pre class="docs-figure__code">{{ variable?.source }}</pre>
    </div>

    <div class="docs-figure__section">
      <p class="docs-figure__label">Named read in the plan</p>
      <pre class="docs-figure__code">{{ planLine }}</pre>
    </div>

    <div class="docs-figure__section read-figure__result" aria-live="polite">
      <template v-if="outcome?.kind === 'stored'">
        <p class="docs-figure__label">Stored as <code>{{ outcome.mediaType }}</code></p>
        <p v-if="outcome.binary" class="read-figure__note">{{ outcome.preview }}</p>
        <pre v-else class="docs-figure__code">{{ outcome.preview }}</pre>
      </template>
      <template v-else-if="outcome?.kind === 'failed'">
        <p class="docs-figure__label read-figure__failed">
          Fails with <code>not-acceptable</code> (406)
        </p>
        <p class="read-figure__note">{{ outcome.message }}</p>
        <dl>
          <dt>Fix</dt>
          <dd>
            <code>{{ outcome.fix }}</code>
          </dd>
          <dt>Available</dt>
          <dd>
            <code>{{ outcome.available.join(", ") }}</code>
          </dd>
        </dl>
      </template>
    </div>

    <figcaption>
      Pick a variable and an <code>accept</code> value to see what the named read stores on marimo
      0.26.0.
    </figcaption>
  </figure>
</template>

<style scoped>
.read-figure__controls {
  display: grid;
  gap: 12px;
}

.read-figure fieldset {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
  margin: 0;
  border: 0;
  padding: 0;
}

.read-figure legend {
  float: left;
  width: 100%;
  margin-bottom: 2px;
}

.read-figure fieldset label {
  position: relative;
  border: 1px solid var(--vp-c-divider);
  border-radius: var(--docs-radius-control);
  padding: 3px 10px;
  color: var(--vp-c-text-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 18px;
  cursor: pointer;
  touch-action: manipulation;
  overflow-wrap: anywhere;
}

.read-figure fieldset label:hover {
  color: var(--vp-c-text-1);
}

.read-figure fieldset label:has(input:checked) {
  border-color: var(--vp-c-border);
  background: var(--vp-c-default-soft);
  color: var(--vp-c-text-1);
}

/* The radio stays in the accessibility tree and takes focus. Its label draws
   the choice. */
.read-figure fieldset input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: pointer;
}

.vp-doc .read-figure fieldset code,
.vp-doc .read-figure .docs-figure__label code {
  padding: 0;
  background: transparent;
  color: inherit;
  font-size: inherit;
}

.read-figure__result {
  min-height: 132px;
}

.vp-doc .read-figure__note {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
}

.vp-doc .read-figure__failed {
  color: var(--vp-c-danger-1);
}

.vp-doc .read-figure dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 2px 12px;
  margin: 8px 0 0;
  font-size: 13px;
}

.vp-doc .read-figure dt {
  margin: 0;
  color: var(--vp-c-text-2);
  font-weight: 400;
}

.vp-doc .read-figure dd {
  margin: 0;
  overflow-wrap: anywhere;
}

@media (max-width: 639px), (pointer: coarse) {
  .read-figure fieldset {
    gap: 8px;
  }

  .read-figure fieldset label {
    display: inline-flex;
    align-items: center;
    min-height: 40px;
    padding: 0 14px;
    font-size: 13px;
  }
}
</style>
