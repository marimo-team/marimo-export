<script setup lang="ts">
import { computed, inject, onBeforeUnmount, onMounted, ref, useId, watch } from "vue";

import { scrollyKey, settled } from "./explainer/context";
import EncodingFigure from "./explainer/EncodingFigure.vue";
import EntityLegend from "./explainer/EntityLegend.vue";
import EntityRef from "./explainer/EntityRef.vue";
import { stepPlans } from "./explainer/flow";
import type { FigureName } from "./explainer/flow";
import FlowMap from "./explainer/FlowMap.vue";
import HostFigure from "./explainer/HostFigure.vue";
import MonthlyFigure from "./explainer/MonthlyFigure.vue";
import NotebookFigure from "./explainer/NotebookFigure.vue";
import ReaderFigure from "./explainer/ReaderFigure.vue";
import RecordingFigure from "./explainer/RecordingFigure.vue";
import WeeklyFigure from "./explainer/WeeklyFigure.vue";

const figures = {
  encoding: EncodingFigure,
  host: HostFigure,
  monthly: MonthlyFigure,
  notebook: NotebookFigure,
  reader: ReaderFigure,
  recording: RecordingFigure,
  weekly: WeeklyFigure,
};

const beat = 650;

const props = withDefaults(
  defineProps<{
    /** One line under the figure. Text between backticks renders as code. */
    caption: string;
    figure: FigureName;
    number: number | string;
    /** The step of the figure's story to show, counted from zero. */
    state?: number;
    title: string;
  }>(),
  { state: 0 },
);

const scrolly = inject(scrollyKey);
if (scrolly === undefined) {
  throw new Error("ScrollyStep must be placed inside Scrolly.");
}
const { activation, active, count, wide } = scrolly;
const index = scrolly.register();

const plan = computed(() => {
  const found = stepPlans[props.figure][props.state];
  if (found === undefined) {
    throw new Error(`Figure "${props.figure}" has no state ${props.state}.`);
  }
  return found;
});

const titleId = useId();
const frame = ref<HTMLElement>();
// The server and a page without scripts render the final frame of every step.
const tick = ref(settled);
const isActive = computed(() => active.value === index);
const captionParts = computed(() => props.caption.split("`"));
/** The caption code spans that name an entity, a state, or an input vector. */
const captionMarks = new Map<string, { e?: string; s?: string }>([
  ["days", { e: "days" }],
  ["summary", { e: "summary" }],
  ["report", { e: "report" }],
  ["weekly", { s: "weekly" }],
  ["monthly", { s: "monthly" }],
  ['{"days":7}', { e: "days", s: "weekly" }],
  ['{"days":30}', { e: "days", s: "monthly" }],
]);
const beatsDone = computed(() => Math.min(tick.value, plan.value.beats));
let timer: number | undefined;
let observer: IntersectionObserver | undefined;
let reducedMotion: MediaQueryList | undefined;
let played = false;

const stop = (): void => {
  window.clearInterval(timer);
  timer = undefined;
};

const advance = (): void => {
  tick.value += 1;
  if (tick.value > plan.value.beats) {
    stop();
    tick.value = settled;
  }
};

const play = (): void => {
  stop();
  played = true;
  if (reducedMotion?.matches) {
    tick.value = settled;
    return;
  }
  tick.value = 0;
  timer = window.setInterval(advance, beat);
};

/** Moves one beat forward and leaves the figure there. */
const step = (): void => {
  stop();
  played = true;
  if (tick.value === settled) {
    tick.value = 0;
  }
  advance();
};

// In the sticky layout every figure of a part shares one place on screen, so
// a figure plays when its step reaches the reading line.
watch(activation, () => {
  if (!wide.value) {
    return;
  }
  if (isActive.value) {
    play();
    return;
  }
  stop();
  tick.value = settled;
});

// The stylesheet hides the transport under reduced motion, so a figure that
// was paused or playing when the preference changed has to reach its end.
const settle = (): void => {
  if (reducedMotion?.matches) {
    stop();
    tick.value = settled;
  }
};

onMounted(() => {
  reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  reducedMotion.addEventListener("change", settle);
  if (frame.value === undefined) {
    return;
  }
  // In the stacked layout each figure sits under its step and plays once when
  // it scrolls into view.
  observer = new IntersectionObserver(
    (entries) => {
      if (wide.value || played || !entries.some((entry) => entry.isIntersecting)) {
        return;
      }
      play();
    },
    { threshold: 0.4 },
  );
  observer.observe(frame.value);
});

onBeforeUnmount(() => {
  stop();
  observer?.disconnect();
  reducedMotion?.removeEventListener("change", settle);
});
</script>

<template>
  <section class="hw-step" :class="{ 'is-active': isActive }">
    <div class="hw-step__prose">
      <slot />
    </div>
    <div class="hw-step__stage" :inert="wide && !isActive">
      <div ref="frame" class="hw-frame">
        <FlowMap :at="plan.at" />
        <figure class="hw-figure" :aria-labelledby="titleId">
          <div class="hw-figure__head">
            <div :id="titleId" class="hw-figure__name">
              <span class="hw-figure__number">Figure {{ number }}</span>
              <strong class="hw-figure__title">{{ title }}</strong>
            </div>
            <span
              v-if="count > 0"
              class="hw-figure__steps"
              role="img"
              :aria-label="`Step ${index + 1} of ${count} in this part`"
            >
              <span
                v-for="n in count"
                :key="n"
                class="hw-figure__pip"
                :class="{ 'is-past': n - 1 < index, 'is-current': n - 1 === index }"
              />
            </span>
          </div>
          <div class="hw-figure__body">
            <div class="hw-figure__content">
              <component :is="figures[figure]" :state="state" :tick="tick" />
            </div>
          </div>
          <figcaption class="hw-figure__caption">
            <div class="hw-figure__caption-text">
              <template v-for="(part, position) in captionParts" :key="position">
                <template v-if="position % 2 === 0">{{ part }}</template>
                <EntityRef v-else-if="captionMarks.has(part)" v-bind="captionMarks.get(part)">
                  <code>{{ part }}</code>
                </EntityRef>
                <code v-else>{{ part }}</code>
              </template>
            </div>
          </figcaption>
        </figure>
        <div class="hw-frame__foot">
          <EntityLegend />
          <div class="hw-transport">
            <span class="hw-transport__beats" aria-hidden="true">
              <span
                v-for="n in plan.beats"
                :key="n"
                class="hw-transport__beat"
                :class="{ 'is-done': n <= beatsDone }"
              />
            </span>
            <button
              type="button"
              class="hw-button"
              :aria-label="`Advance figure ${number} by one beat`"
              @click="step"
            >
              Step
            </button>
            <button
              type="button"
              class="hw-button"
              :aria-label="`Replay figure ${number}`"
              @click="play"
            >
              Replay
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
