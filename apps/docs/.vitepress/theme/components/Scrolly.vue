<script setup lang="ts">
import { onBeforeUnmount, onMounted, provide, ref } from "vue";

import { scrollyKey, wideQuery } from "./explainer/context";
import { useLinking } from "./explainer/link";
import "./explainer/explainer.css";

const root = ref<HTMLElement>();
const active = ref(0);
const activation = ref(0);
const count = ref(0);
const wide = ref(false);
// The tallest figure and the tallest caption among the steps. The sticky
// layout reserves both, so a part's caption and controls stay in one place.
const reserved = ref({ body: 0, caption: 0 });
let steps = 0;
let observer: IntersectionObserver | undefined;
let edges: IntersectionObserver | undefined;
let media: MediaQueryList | undefined;
let sizes: ResizeObserver | undefined;

provide(scrollyKey, { register: () => steps++, active, activation, count, wide });
useLinking();

const syncWidth = (): void => {
  wide.value = media?.matches ?? false;
};

const tallest = (selector: string): number =>
  Math.ceil(
    Math.max(
      0,
      ...[...(root.value?.querySelectorAll(selector) ?? [])].map(
        (element) => element.getBoundingClientRect().height,
      ),
    ),
  );

const reserve = (): void => {
  reserved.value = {
    body: tallest(".hw-figure__content"),
    caption: tallest(".hw-figure__caption-text"),
  };
};

onMounted(() => {
  sizes = new ResizeObserver(reserve);
  for (const element of root.value?.querySelectorAll(
    ".hw-figure__content, .hw-figure__caption-text",
  ) ?? []) {
    sizes.observe(element);
  }

  media = window.matchMedia(wideQuery);
  syncWidth();
  media.addEventListener("change", syncWidth);

  const elements = [...(root.value?.querySelectorAll<HTMLElement>(".hw-step") ?? [])];
  count.value = elements.length;
  // The root margin leaves a zero-height reading line 40% down the viewport.
  // The step that crosses the line is the one the reader is on.
  observer = new IntersectionObserver(
    (entries) => {
      const entered = entries.filter((entry) => entry.isIntersecting).at(-1);
      if (entered === undefined) {
        return;
      }
      active.value = elements.indexOf(entered.target as HTMLElement);
      activation.value += 1;
    },
    { rootMargin: "-40% 0px -60% 0px" },
  );
  for (const element of elements) {
    observer.observe(element);
  }

  // A jump, such as a heading link, can bring the part into view without any
  // step crossing the reading line. The nearest end of the part then applies.
  edges = new IntersectionObserver(() => {
    const bounds = root.value?.getBoundingClientRect();
    if (bounds === undefined) {
      return;
    }
    const line = window.innerHeight * 0.4;
    if (bounds.top > line) {
      active.value = 0;
    } else if (bounds.bottom < line) {
      active.value = elements.length - 1;
    }
  });
  if (root.value !== undefined) {
    edges.observe(root.value);
  }
});

onBeforeUnmount(() => {
  observer?.disconnect();
  edges?.disconnect();
  sizes?.disconnect();
  media?.removeEventListener("change", syncWidth);
});
</script>

<template>
  <div
    ref="root"
    class="hw-scrolly"
    :style="{
      '--hw-body-height': `${reserved.body}px`,
      '--hw-caption-height': `${reserved.caption}px`,
    }"
  >
    <slot />
  </div>
</template>
