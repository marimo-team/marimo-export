<script setup lang="ts">
import { pinned, sameTarget, useLinking } from "./link";

const entities = ["days", "summary", "report"].map((e) => ({ e, s: undefined }));
useLinking();
</script>

<template>
  <div class="hw-legend" role="group" aria-label="Keep one name highlighted in every figure">
    <span class="hw-legend__label">Follow</span>
    <button
      v-for="target in entities"
      :key="target.e"
      type="button"
      class="hw-chip hw-e"
      :data-e="target.e"
      :aria-pressed="sameTarget(pinned, target)"
    >
      {{ target.e }}
    </button>
  </div>
</template>
