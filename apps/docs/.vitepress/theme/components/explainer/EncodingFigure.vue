<script setup lang="ts">
import { useBeats } from "./context";
import type { FigureProps } from "./context";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);
</script>

<template>
  <div class="hw-flow">
    <div class="hw-flow__head">
      <span><b>summary</b> <span class="hw-dim">as data</span></span>
      <span><b>report</b> <span class="hw-dim">in display form</span></span>
    </div>

    <div class="hw-flow__band">
      <div class="hw-flow__label">Read request</div>
      <div class="hw-pair">
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(0, 1) }">
          <span>"name":"summary"</span>
          <span>"accept":["application/json"]</span>
          <span>"transform":null,"rules":[]</span>
        </div>
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(0, 1) }">
          <span>"name":"report"</span>
          <span>"accept":[]</span>
          <span>"transform":null,"rules":[]</span>
        </div>
      </div>
    </div>

    <div class="hw-flow__band hw-flow__band--host">
      <div class="hw-flow__label">Host runtime <span class="hw-dim">encodes</span></div>
      <div class="hw-pair">
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(0, 2) }">
          <span class="hw-dim">scratch execution 446c45fb</span>
          <span>summary is a dict</span>
        </div>
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(0, 2) }">
          <span class="hw-dim">scratch execution aa7285eb</span>
          <span>report is an _md object</span>
        </div>
        <div
          class="hw-flow__box hw-in"
          :class="{ 'is-on': at(1, 1), 'is-fresh': state === 1, 'hw-later': state < 1 }"
        >
          <span class="hw-dim">represent</span>
          <span>accepted "application/json"</span>
          <span>encodes the dict as JSON</span>
        </div>
        <div
          class="hw-flow__box hw-in"
          :class="{ 'is-on': at(2, 1), 'is-fresh': state === 2, 'hw-later': state < 2 }"
        >
          <span class="hw-dim">final expression</span>
          <span>marimo formats the object</span>
          <span>accepted "*/*"</span>
        </div>
      </div>
    </div>

    <div class="hw-flow__band" :class="{ 'hw-later': state < 1 }">
      <div class="hw-flow__label">Bytes and a media type</div>
      <div class="hw-pair">
        <div
          class="hw-flow__box hw-in"
          :class="{ 'is-on': at(1, 2), 'is-fresh': state === 1, 'hw-later': state < 1 }"
        >
          <span><b>application/json</b>, 32 B</span>
          <span>{"days":7,"label":"Last 7 days"}</span>
          <span class="hw-dim">sha256 b6054216cad7</span>
        </div>
        <div
          class="hw-flow__box hw-in"
          :class="{ 'is-on': at(2, 2), 'is-fresh': state === 2, 'hw-later': state < 2 }"
        >
          <span><b>text/markdown</b>, 172 B</span>
          <span>&lt;span class="markdown prose …</span>
          <span class="hw-dim">sha256 62d4a3e0b52a</span>
        </div>
      </div>
    </div>

    <div class="hw-flow__band hw-flow__band--reader" :class="{ 'hw-later': state < 3 }">
      <div class="hw-flow__label">Reader <span class="hw-dim">decodes</span></div>
      <div class="hw-pair">
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(3, 1), 'is-fresh': state === 3 }">
          <span class="hw-dim">media.json()</span>
          <span>{"days":7,"label":"Last 7 days"}</span>
        </div>
        <div class="hw-flow__box hw-in" :class="{ 'is-on': at(3, 1), 'is-fresh': state === 3 }">
          <span class="hw-dim">media.text()</span>
          <span>… &lt;h2 id="last-7-days"&gt;Last 7 days&lt;/h2&gt; …</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.hw-flow {
  display: grid;
  gap: 4px;
}

.hw-flow__head {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 0 10px;
  font-size: 12.5px;
}

.hw-flow__band {
  display: grid;
  gap: 6px;
  padding: 6px 10px 8px;
  border-radius: 8px;
}

.hw-flow__band--host,
.hw-flow__band--reader {
  background: var(--vp-c-bg-soft);
}

.hw-flow__label {
  font-size: 11.5px;
  font-weight: 600;
}

.hw-flow__label .hw-dim {
  font-weight: 400;
}

.hw-flow__box {
  display: grid;
  align-content: start;
  min-width: 0;
  padding: 5px 8px;
  border: 1px solid var(--vp-c-text-2);
  border-radius: 6px;
  background: var(--vp-c-bg);
  font-family: var(--vp-font-family-mono);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.hw-flow__box.is-fresh {
  border-color: var(--vp-c-brand-1);
}

.hw-flow__band .hw-pair {
  align-items: stretch;
}

@container hw-figure (max-width: 440px) {
  .hw-flow__head {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }

  .hw-flow__band .hw-pair {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
  }
}
</style>
