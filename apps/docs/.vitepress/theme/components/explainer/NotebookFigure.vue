<script setup lang="ts">
import { data as code } from "./snippets.data";
import CodeLines from "./CodeLines.vue";
import MoSlider from "./MoSlider.vue";
</script>

<template>
  <div class="hw-nb">
    <div class="hw-filename">report.py</div>
    <section class="hw-cell" aria-label="Cell 1">
      <CodeLines :lines="code.cells[0] ?? []" />
    </section>
    <section class="hw-cell" aria-label="Cell 2">
      <div class="hw-cell__out"><MoSlider :value="7" /></div>
      <CodeLines :lines="code.cells[1] ?? []" />
    </section>
    <section class="hw-cell" aria-label="Cell 3">
      <div class="hw-cell__out">
        <pre class="hw-mo-json">{
  <span class="hw-mo-key">"days"</span>: <span class="hw-mo-number">7</span>,
  <span class="hw-mo-key">"label"</span>: <span class="hw-mo-string">"Last 7 days"</span>
}</pre>
      </div>
      <CodeLines :lines="code.cells[2] ?? []" />
    </section>
    <section class="hw-cell" aria-label="Cell 4">
      <div class="hw-cell__out hw-mo-md">
        <p class="hw-mo-md__heading">Last 7 days</p>
        <p>Selected window: <strong>7 days</strong></p>
      </div>
      <CodeLines :lines="code.cells[3] ?? []" />
    </section>
  </div>
</template>
