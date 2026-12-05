<script setup lang="ts">
import EntityRef from "./EntityRef.vue";

defineProps<{
  /** Shows the recording verified and installed at its destination. */
  installed?: boolean;
}>();

// The manifest lists `monthly` first. The verifier checks each state document
// and then its media before it opens the next document, so the rows keep that
// order.
const states = [
  {
    alias: "monthly",
    inputs: '{"days":30}',
    path: "states/20cf08b9d5d3….json",
    size: "7,489 B",
    media: [
      { read: "summary", path: "media/6c2c651db6d5…", type: "application/json", size: "34 B" },
      { read: "report", path: "media/6ed7e61c366c…", type: "text/markdown", size: "175 B" },
    ],
  },
  {
    alias: "weekly",
    inputs: '{"days":7}',
    path: "states/3660c7f1c3b0….json",
    size: "7,077 B",
    media: [
      { read: "summary", path: "media/b6054216cad7…", type: "application/json", size: "32 B" },
      { read: "report", path: "media/62d4a3e0b52a…", type: "text/markdown", size: "172 B" },
    ],
  },
];
</script>

<template>
  <div class="hw-disk">
    <div class="hw-disk__path">
      <span>{{ installed ? "dist/report/" : "dist/.report.staging-j1dlpzt8/" }}</span>
      <span class="hw-dim">{{ installed ? "installed, 7 files" : "staging" }}</span>
    </div>
    <ul class="hw-tree">
      <li>
        <div class="hw-file">
          <span class="hw-file__path">recording.json</span>
          <span class="hw-file__role">default "weekly"</span>
          <span class="hw-file__size">981 B</span>
          <span class="hw-check" :class="{ 'hw-later': !installed }">
            <span aria-hidden="true">✓</span><span class="visually-hidden">validated</span>
          </span>
        </div>
        <ul>
          <li v-for="state in states" :key="state.alias">
            <div class="hw-file">
              <span class="hw-file__path">{{ state.path }}</span>
              <span class="hw-file__role">{{ state.alias }} {{ state.inputs }}</span>
              <span class="hw-file__size">{{ state.size }}</span>
              <span class="hw-check" :class="{ 'hw-later': !installed }">
                <span aria-hidden="true">✓</span><span class="visually-hidden">verified</span>
              </span>
            </div>
            <ul>
              <li v-for="file in state.media" :key="file.path">
                <div class="hw-file">
                  <span class="hw-file__path">{{ file.path }}</span>
                  <span class="hw-file__role">
                    <EntityRef :e="file.read">{{ file.read }}</EntityRef> {{ file.type }}
                  </span>
                  <span class="hw-file__size">{{ file.size }}</span>
                  <span class="hw-check" :class="{ 'hw-later': !installed }">
                    <span aria-hidden="true">✓</span><span class="visually-hidden">verified</span>
                  </span>
                </div>
              </li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </div>
</template>
