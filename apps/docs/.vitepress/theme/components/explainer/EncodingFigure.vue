<script setup lang="ts">
import Bytes from "./Bytes.vue";
import { useBeats } from "./context";
import type { FigureProps } from "./context";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);
</script>

<template>
  <div class="hw-pipe">
    <div class="hw-pair hw-pipe__heads">
      <span>
        <span class="hw-e" data-e="summary" data-s="weekly">summary</span>
        <span class="hw-dim"> as data</span>
      </span>
      <span>
        <span class="hw-e" data-e="report" data-s="weekly">report</span>
        <span class="hw-dim"> in display form</span>
      </span>
    </div>

    <section class="hw-band">
      <h4 class="hw-band__title">
        <span class="hw-label">Read request</span>
        <span class="hw-dim">marimo-export sends it</span>
      </h4>
      <div class="hw-pair">
        <div
          class="hw-box hw-eb hw-in"
          data-e="summary"
          data-s="weekly"
          :class="{ 'is-on': at(0, 1) }"
        >
          <span>"name": "summary"</span>
          <span>"accept": ["application/json"]</span>
          <span class="hw-dim">"transform": null, "rules": []</span>
        </div>
        <div
          class="hw-box hw-eb hw-in"
          data-e="report"
          data-s="weekly"
          :class="{ 'is-on': at(0, 1) }"
        >
          <span>"name": "report"</span>
          <span>"accept": []</span>
          <span class="hw-dim">"transform": null, "rules": []</span>
        </div>
      </div>
    </section>

    <section class="hw-band hw-band--soft">
      <h4 class="hw-band__title">
        <span class="hw-label">Host runtime</span>
        <span class="hw-dim">encodes beside the value</span>
      </h4>
      <div class="hw-pair">
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="summary"
          data-s="weekly"
          :class="{ 'is-on': at(0, 2) }"
        >
          <span class="hw-dim">scratch execution 446c45fb</span>
          <span>summary is a dict</span>
        </div>
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="report"
          data-s="weekly"
          :class="{ 'is-on': at(0, 2) }"
        >
          <span class="hw-dim">scratch execution aa7285eb</span>
          <span>report is an _md object</span>
        </div>
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="summary"
          data-s="weekly"
          :class="{ 'is-on': at(1, 1), 'is-fresh': state === 1, 'hw-later': state < 1 }"
        >
          <span class="hw-dim">represent</span>
          <span>accepted "application/json"</span>
          <span>encodes the dict as JSON</span>
        </div>
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="report"
          data-s="weekly"
          :class="{ 'is-on': at(2, 1), 'is-fresh': state === 2, 'hw-later': state < 2 }"
        >
          <span class="hw-dim">final expression</span>
          <span>marimo formats the object</span>
          <span>accepted "*/*"</span>
        </div>
      </div>
    </section>

    <section class="hw-band" :class="{ 'hw-later': state < 1 }">
      <h4 class="hw-band__title">
        <span class="hw-label">Bytes and a media type</span>
        <span class="hw-dim">the answer</span>
      </h4>
      <div class="hw-pair">
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="summary"
          data-s="weekly"
          :class="{ 'is-on': at(1, 2), 'is-fresh': state === 1, 'hw-later': state < 1 }"
        >
          <span><b>application/json</b>, 32 B</span>
          <Bytes text='{"days":7,"label":"Last 7 days"}' :on="at(1, 2)" />
          <span class="hw-dim hw-in" :class="{ 'is-on': at(1, 3) }">sha256 b6054216cad7</span>
        </div>
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="report"
          data-s="weekly"
          :class="{ 'is-on': at(2, 2), 'is-fresh': state === 2, 'hw-later': state < 2 }"
        >
          <span><b>text/markdown</b>, 172 B</span>
          <span>&lt;span class="markdown prose …</span>
          <span class="hw-dim">sha256 62d4a3e0b52a</span>
        </div>
      </div>
    </section>

    <section class="hw-band hw-band--soft" :class="{ 'hw-later': state < 3 }">
      <h4 class="hw-band__title">
        <span class="hw-label">Reader</span>
        <span class="hw-dim">decodes</span>
      </h4>
      <div class="hw-pair">
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="summary"
          data-s="weekly"
          :class="{ 'is-on': at(3, 1), 'is-fresh': state === 3 }"
        >
          <span class="hw-dim">media.json()</span>
          <span>{"days":7,"label":"Last 7 days"}</span>
        </div>
        <div
          class="hw-box hw-box--next hw-eb hw-in"
          data-e="report"
          data-s="weekly"
          :class="{ 'is-on': at(3, 1), 'is-fresh': state === 3 }"
        >
          <span class="hw-dim">media.text()</span>
          <span>… &lt;h2 id="last-7-days"&gt;Last 7 days&lt;/h2&gt; …</span>
        </div>
      </div>
    </section>
  </div>
</template>
