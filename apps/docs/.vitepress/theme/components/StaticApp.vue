<script setup lang="ts">
import { withBase } from "vitepress";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { documentationExamples } from "../../../example";
import type { DocumentationExampleName } from "../../../example";

type TabKey = "application" | "notebook";

const props = withDefaults(
  defineProps<{ compact?: boolean; example?: DocumentationExampleName }>(),
  {
    compact: false,
    example: "market",
  },
);

const documentationExample = computed(() => documentationExamples[props.example]);
const selectedKey = ref<TabKey>(documentationExample.value.defaultTab);
const loaded = ref(false);
const frame = ref<HTMLIFrameElement>();
const frameHeight = ref(720);
const frameKey = ref(0);
let resizeObserver: ResizeObserver | undefined;
let mutationObserver: MutationObserver | undefined;

const selected = computed(
  () =>
    documentationExample.value.tabs.find((candidate) => candidate.key === selectedKey.value) ??
    documentationExample.value.tabs[0],
);
const href = computed(() => withBase(selected.value.href));

const expandNotebookDocument = (document: Document): HTMLElement | undefined => {
  if (selected.value.key !== "notebook") {
    return undefined;
  }
  const app = document.querySelector<HTMLElement>("#App");
  if (app === null) {
    return undefined;
  }
  // Marimo's static HTML fixes its root to the iframe viewport. Expand its
  // same-origin wrappers so the documentation page owns vertical scrolling.
  let element: HTMLElement | null = app;
  while (element !== null) {
    element.style.setProperty("height", "auto", "important");
    element.style.setProperty("min-height", "0", "important");
    element.style.setProperty("width", "100%", "important");
    element.style.setProperty("max-width", "100%", "important");
    element.style.setProperty("overflow-x", "hidden", "important");
    element.style.setProperty("overflow-y", "visible", "important");
    if (element === document.body) {
      break;
    }
    element = element.parentElement;
  }
  document.documentElement.style.setProperty("height", "auto", "important");
  document.documentElement.style.setProperty("width", "100%", "important");
  document.documentElement.style.setProperty("max-width", "100%", "important");
  document.documentElement.style.setProperty("overflow-x", "hidden", "important");
  document.documentElement.style.setProperty("overflow-y", "visible", "important");
  return app;
};

const measure = (): void => {
  const document = frame.value?.contentDocument;
  if (!document?.body) {
    return;
  }
  const notebook = expandNotebookDocument(document);
  if (notebook !== undefined) {
    frameHeight.value = Math.ceil(notebook.getBoundingClientRect().top + notebook.scrollHeight);
    return;
  }
  frameHeight.value = Math.max(document.body.scrollHeight, document.body.offsetHeight);
};

const resetFrame = (key: TabKey): void => {
  resizeObserver?.disconnect();
  mutationObserver?.disconnect();
  selectedKey.value = key;
  loaded.value = false;
  frameHeight.value = 720;
  frameKey.value += 1;
};

const select = (key: TabKey): void => {
  if (selectedKey.value === key) {
    return;
  }
  resetFrame(key);
};

watch(
  () => props.example,
  () => resetFrame(documentationExample.value.defaultTab),
);

const markLoaded = (): void => {
  resizeObserver?.disconnect();
  mutationObserver?.disconnect();
  const document = frame.value?.contentDocument;
  if (!document?.body) {
    return;
  }
  const observe = (): boolean => {
    const notebook = expandNotebookDocument(document);
    if (selected.value.key === "notebook" && notebook === undefined) {
      return false;
    }
    measure();
    resizeObserver = new ResizeObserver(measure);
    resizeObserver.observe(notebook ?? document.body);
    loaded.value = true;
    return true;
  };
  if (observe()) {
    return;
  }
  mutationObserver = new MutationObserver(() => {
    if (!observe()) {
      return;
    }
    mutationObserver?.disconnect();
  });
  mutationObserver.observe(document.body, { childList: true, subtree: true });
};

onMounted(() => {
  // A server-rendered iframe can finish loading before hydration attaches @load.
  const document = frame.value?.contentDocument;
  if (document?.readyState === "complete" && document.URL !== "about:blank") {
    markLoaded();
  }
});

onBeforeUnmount(() => {
  resizeObserver?.disconnect();
  mutationObserver?.disconnect();
});
</script>

<template>
  <figure class="static-app" :class="{ 'static-app--compact': props.compact }">
    <figcaption class="static-app__header">
      <div class="static-app__title">
        <p class="static-app__name">{{ documentationExample.name }}</p>
        <p v-if="!props.compact" class="static-app__caption" aria-live="polite">
          {{ selected.caption }}
        </p>
      </div>

      <div class="static-app__tabs" role="group" aria-label="Notebook or exported app">
        <button
          v-for="tab in documentationExample.tabs"
          :key="tab.key"
          type="button"
          :aria-pressed="selected.key === tab.key"
          @click="select(tab.key)"
        >
          {{ tab.label }}
        </button>
      </div>

      <a
        class="static-app__open"
        :href="href"
        target="_blank"
        rel="noopener noreferrer"
        :aria-label="`Open ${selected.label.toLowerCase()} full page`"
      >
        Open
        <svg viewBox="0 0 12 12" aria-hidden="true">
          <path d="M3.5 2.5h6v6M9.5 2.5l-7 7" />
        </svg>
      </a>
    </figcaption>

    <div class="static-app__viewport" :data-kind="selected.key" :aria-busy="!loaded">
      <div v-if="!loaded" class="static-app__loading" role="status">
        Loading {{ selected.label.toLowerCase() }}…
      </div>
      <iframe
        :key="frameKey"
        ref="frame"
        :src="href"
        :style="{ height: `${frameHeight}px` }"
        :title="selected.title"
        allow="clipboard-write; fullscreen"
        allowfullscreen
        loading="eager"
        referrerpolicy="strict-origin-when-cross-origin"
        scrolling="no"
        @load="markLoaded"
      />
    </div>

    <p v-if="!props.compact" class="static-app__sources">
      <span>Source</span>
      <a :href="documentationExample.source.notebook" target="_blank" rel="noopener noreferrer">
        Notebook
      </a>
      <a :href="documentationExample.source.plan" target="_blank" rel="noopener noreferrer">
        Recording plan
      </a>
      <a :href="documentationExample.source.application" target="_blank" rel="noopener noreferrer">
        Application
      </a>
    </p>
  </figure>
</template>

<style scoped>
.static-app {
  container-type: inline-size;
  margin: 2rem 0 2.5rem;
  overflow: hidden;
  border: 1px solid var(--vp-c-divider);
  border-radius: 8px;
  background: var(--vp-c-bg);
}

/* The example applications and marimo's static notebook paint a light page.
   The frame keeps the light palette in dark mode so both read as one surface. */
.dark .static-app {
  --vp-c-bg: #ffffff;
  --vp-c-divider: #e0e1e6;
  --vp-c-text-1: #1c2024;
  --vp-c-text-2: #60646c;
  --vp-c-text-3: #6b6f77;
  --vp-c-default-soft: #f0f0f3;
  --vp-c-brand-1: #1c7361;
  color-scheme: light;
}

.static-app__header {
  display: grid;
  grid-template-areas: "title tabs open";
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 8px 16px;
  align-items: center;
  padding: 10px 14px;
}

.static-app__title {
  grid-area: title;
  min-width: 0;
}

.static-app__name,
.static-app__caption {
  margin: 0;
}

.static-app__name {
  color: var(--vp-c-text-1);
  font-size: 13px;
  font-weight: 600;
  line-height: 20px;
}

.static-app__caption {
  color: var(--vp-c-text-2);
  font-size: 12px;
  line-height: 18px;
}

.static-app__tabs {
  grid-area: tabs;
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
}

.static-app__tabs button {
  border-radius: 4px;
  padding: 3px 10px;
  color: var(--vp-c-text-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 18px;
  white-space: nowrap;
  touch-action: manipulation;
}

.static-app__tabs button:hover {
  color: var(--vp-c-text-1);
}

.static-app__tabs button[aria-pressed="true"] {
  background: var(--vp-c-default-soft);
  color: var(--vp-c-text-1);
}

.static-app__open {
  grid-area: open;
  display: inline-flex;
  gap: 4px;
  align-items: center;
  color: var(--vp-c-text-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 18px;
  text-decoration: none;
}

.static-app__open svg {
  width: 11px;
  height: 11px;
  fill: none;
  stroke: currentcolor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.4;
}

.static-app__open:hover,
.static-app__sources a:hover {
  color: var(--vp-c-text-1);
}

.static-app__header :is(a, button):focus-visible,
.static-app__sources a:focus-visible {
  outline: 2px solid var(--vp-c-brand-1);
  outline-offset: 2px;
}

.static-app__viewport {
  position: relative;
  border-top: 1px solid var(--vp-c-divider);
  background: #ffffff;
  line-height: 0;
}

.static-app__viewport iframe {
  display: block;
  width: 100%;
  border: 0;
}

.static-app__loading {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: grid;
  place-content: center;
  background: var(--vp-c-bg);
  color: var(--vp-c-text-2);
  font-size: 13px;
  line-height: 20px;
}

.static-app__sources {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 16px;
  margin: 0;
  border-top: 1px solid var(--vp-c-divider);
  padding: 8px 14px;
  color: var(--vp-c-text-3);
  font-size: 12px;
  line-height: 18px;
}

.static-app__sources a {
  color: var(--vp-c-text-2);
  font-weight: 400;
  text-decoration: none;
}

/* A narrow frame gives each control a row a thumb can reach. */
@container (max-width: 30rem) {
  .static-app__header {
    grid-template-areas:
      "title open"
      "tabs tabs";
    grid-template-columns: minmax(0, 1fr) auto;
  }

  .static-app__tabs {
    display: grid;
    grid-auto-columns: minmax(0, 1fr);
    grid-auto-flow: column;
  }

  .static-app__tabs button {
    min-height: 40px;
    font-size: 13px;
  }

  .static-app__open {
    align-self: start;
    min-height: 40px;
    margin: -10px -8px 0 0;
    padding: 0 8px;
    font-size: 13px;
  }

  .static-app__sources {
    gap: 0 20px;
    padding-block: 2px;
  }

  .static-app__sources :is(a, span) {
    display: inline-flex;
    align-items: center;
    min-height: 40px;
  }
}

@media (max-width: 639px) {
  .static-app {
    margin-inline: -24px;
    border-right: 0;
    border-left: 0;
    border-radius: 0;
  }

  .static-app__header,
  .static-app__sources {
    padding-inline: 24px;
  }
}
</style>
