<script setup lang="ts">
import "./explainer.css";

const nodes = [
  {
    label: "Notebook",
    name: "report.py",
    role: "Defines the days slider, the summary dictionary, and the report.",
  },
  {
    label: "Host",
    name: "marimo edit",
    role: "Runs the notebook and serves its records over Host Protocol v1.",
  },
  {
    label: "marimo-export",
    name: "marimo-export record",
    role: "Sets inputs, reads each value in the runtime, and stages every state.",
  },
  {
    label: "Recording",
    name: "dist/report",
    role: "Holds one manifest, with state documents and media named by SHA-256.",
  },
  {
    label: "Reader",
    name: "@marimo-team/marimo-export",
    role: "Verifies and decodes the files in a browser, with no host.",
  },
];
</script>

<template>
  <div class="hw-map">
    <ol class="hw-map__nodes" aria-label="The flow of one recording">
      <li v-for="node in nodes" :key="node.label" class="hw-map__node">
        <span class="hw-map__top">
          <span class="hw-map__dot" aria-hidden="true" />
          <span class="hw-map__label">{{ node.label }}</span>
          <span class="hw-map__edge" aria-hidden="true" />
        </span>
        <code class="hw-map__name">{{ node.name }}</code>
        <span class="hw-map__role">{{ node.role }}</span>
      </li>
    </ol>
  </div>
</template>
