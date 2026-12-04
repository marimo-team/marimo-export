<script setup lang="ts">
import { computed, inject } from "vue";
import type { Component } from "vue";

import CaptureFigure from "./explainer/CaptureFigure.vue";
import { scrollyKey } from "./explainer/context";
import EncodingFigure from "./explainer/EncodingFigure.vue";
import EntityRef from "./explainer/EntityRef.vue";
import NotebookFigure from "./explainer/NotebookFigure.vue";
import PlanFigure from "./explainer/PlanFigure.vue";
import ReaderFigure from "./explainer/ReaderFigure.vue";
import RecordingFigure from "./explainer/RecordingFigure.vue";
import RunFigure from "./explainer/RunFigure.vue";
import VariablesFigure from "./explainer/VariablesFigure.vue";
import WriteFigure from "./explainer/WriteFigure.vue";

const figures = {
  notebook: { is: NotebookFigure },
  plan: { is: PlanFigure },
  run: { is: RunFigure },
  variables: { is: VariablesFigure },
  reads: { is: CaptureFigure },
  recheck: { is: CaptureFigure, props: { staged: true } },
  write: { is: WriteFigure },
  revisions: { is: VariablesFigure, props: { compare: true } },
  encoding: { is: EncodingFigure },
  staged: { is: RecordingFigure },
  installed: { is: RecordingFigure, props: { installed: true } },
  open: { is: ReaderFigure },
  read: { is: ReaderFigure, props: { reads: true } },
} satisfies Record<string, { is: Component; props?: Record<string, boolean> }>;

const props = defineProps<{
  /** One line under the figure. Text between backticks renders as code. */
  caption: string;
  figure: keyof typeof figures;
  number: number | string;
}>();

const scrolly = inject(scrollyKey);
if (scrolly === undefined) {
  throw new Error("ScrollyStep must be placed inside Scrolly.");
}
const { active, wide } = scrolly;
const index = scrolly.register();

const figure = computed<{ is: Component; props?: Record<string, boolean> }>(
  () => figures[props.figure],
);
const isActive = computed(() => active.value === index);
const captionParts = computed(() => props.caption.split("`"));
const entities = new Set(["days", "summary", "report"]);
</script>

<template>
  <section class="hw-step" :class="{ 'is-active': isActive }">
    <div class="hw-step__prose">
      <slot />
    </div>
    <div class="hw-step__stage" :inert="wide && !isActive">
      <figure class="hw-figure">
        <div class="hw-figure__body">
          <div class="hw-figure__content">
            <component :is="figure.is" v-bind="figure.props" />
          </div>
        </div>
        <figcaption class="hw-figure__caption">
          <div class="hw-figure__caption-text">
            <span class="hw-figure__number">Figure {{ number }}</span>
            <template v-for="(part, position) in captionParts" :key="position">
              <template v-if="position % 2 === 0">{{ part }}</template>
              <EntityRef v-else-if="entities.has(part)" :e="part">
                <code>{{ part }}</code>
              </EntityRef>
              <code v-else>{{ part }}</code>
            </template>
          </div>
        </figcaption>
      </figure>
    </div>
  </section>
</template>
