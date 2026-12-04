<script setup lang="ts">
import { computed, inject, onBeforeUnmount, onMounted, ref, useId, watch } from "vue";

import { scrollyKey, settled } from "./explainer/context";
import EncodingFigure from "./explainer/EncodingFigure.vue";
import HostFigure from "./explainer/HostFigure.vue";
import MonthlyFigure from "./explainer/MonthlyFigure.vue";
import NotebookFigure from "./explainer/NotebookFigure.vue";
import ReaderFigure from "./explainer/ReaderFigure.vue";
import RecordingFigure from "./explainer/RecordingFigure.vue";
import WeeklyFigure from "./explainer/WeeklyFigure.vue";

type FigureName = "notebook" | "host" | "weekly" | "monthly" | "encoding" | "recording" | "reader";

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
    /** How many beats the step's animation runs. */
    ticks?: number;
    title: string;
  }>(),
  { state: 0, ticks: 3 },
);

const scrolly = inject(scrollyKey);
if (scrolly === undefined) {
  throw new Error("ScrollyStep must be placed inside Scrolly.");
}
const { activation, active, wide } = scrolly;
const index = scrolly.register();

const titleId = useId();
const frame = ref<HTMLElement>();
// The server and a page without scripts render the final frame of every step.
const tick = ref(settled);
const isActive = computed(() => active.value === index);
const captionParts = computed(() => props.caption.split("`"));
let timer: number | undefined;
let observer: IntersectionObserver | undefined;
let played = false;

const stop = (): void => {
  window.clearInterval(timer);
  timer = undefined;
};

const play = (): void => {
  stop();
  played = true;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    tick.value = settled;
    return;
  }
  tick.value = 0;
  timer = window.setInterval(() => {
    tick.value += 1;
    if (tick.value > props.ticks) {
      stop();
      tick.value = settled;
    }
  }, beat);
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

onMounted(() => {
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
});
</script>

<template>
  <section class="hw-step" :class="{ 'is-active': isActive }">
    <div class="hw-step__prose">
      <slot />
    </div>
    <div class="hw-step__stage">
      <figure ref="frame" class="hw-figure" :aria-labelledby="titleId">
        <div class="hw-figure__head">
          <div :id="titleId" class="hw-figure__name">
            <span class="hw-figure__number">Figure {{ number }}</span>
            <strong class="hw-figure__title">{{ title }}</strong>
          </div>
          <button
            type="button"
            class="hw-figure__replay"
            :aria-label="`Replay figure ${number}`"
            :tabindex="wide && !isActive ? -1 : undefined"
            @click="play"
          >
            Replay
          </button>
        </div>
        <div class="hw-figure__body">
          <component :is="figures[figure]" :state="state" :tick="tick" />
        </div>
        <figcaption class="hw-figure__caption">
          <template v-for="(part, position) in captionParts" :key="position">
            <code v-if="position % 2 === 1">{{ part }}</code>
            <template v-else>{{ part }}</template>
          </template>
        </figcaption>
      </figure>
    </div>
  </section>
</template>
