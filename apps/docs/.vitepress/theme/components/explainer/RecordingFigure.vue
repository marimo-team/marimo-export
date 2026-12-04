<script setup lang="ts">
import { computed } from "vue";

import Bytes from "./Bytes.vue";
import { useBeats } from "./context";
import type { FigureProps } from "./context";
import FileRow from "./FileRow.vue";

const props = defineProps<FigureProps>();
const { at } = useBeats(props);

// The manifest lists `monthly` first. The verifier checks each state document
// and then its media before it opens the next document.
const verified = {
  manifest: 1,
  monthly: { document: 2, media: 3 },
  weekly: { document: 4, media: 5 },
};
const installed = computed(() => at(2, 6));
const status = computed(() => {
  if (at(2, 7)) {
    return "committed, 7 files";
  }
  return installed.value ? "installed" : "staging";
});
</script>

<template>
  <div class="hw-disk">
    <div class="hw-disk__path">
      <span :key="String(installed)" class="hw-tick">
        {{ installed ? "dist/report/" : "dist/.report.staging-j1dlpzt8/" }}
      </span>
      <span :key="status" class="hw-badge" :class="{ 'hw-badge--accent': at(2, 7) }">
        {{ status }}
      </span>
    </div>

    <dl class="hw-hash" :class="{ 'hw-wide-only': state > 0 }">
      <div>
        <dt>bytes</dt>
        <dd data-e="summary" data-s="weekly">
          <Bytes text='{"days":7,"label":"Last 7 days"}' :on="at(0, 1)" />
          <span class="hw-dim hw-nowrap"> 32 B</span>
        </dd>
      </div>
      <div>
        <dt>SHA-256</dt>
        <dd>
          <span class="hw-digest" :class="{ 'is-on': at(0, 2) }">
            <b class="hw-e" data-e="summary" data-s="weekly">b6054216cad7</b
            >53d83c559bf898044c15f252250f0bd650930002660cc5b35579
          </span>
        </dd>
      </div>
      <div class="hw-in" :class="{ 'is-on': at(0, 3) }">
        <dt>file name</dt>
        <dd>
          media/<b class="hw-e" data-e="summary" data-s="weekly">b6054216cad7</b
          ><span class="hw-dim">53d8…5579</span>
        </dd>
      </div>
    </dl>

    <ul class="hw-tree" :class="{ 'is-linked': at(1, 2) }">
      <li>
        <FileRow
          path="recording.json"
          size="981 B"
          ghost="recording.json is written last"
          check="validated"
          :on="at(1, 1)"
          :fresh="state === 1"
          :checked="at(2, verified.manifest)"
        >
          default "weekly"
        </FileRow>
        <ul>
          <li>
            <FileRow
              path="states/3660c7f1c3b0….json"
              size="7,077 B"
              s="weekly"
              :on="at(0, 3)"
              :fresh="state === 0"
              :checked="at(2, verified.weekly.document)"
            >
              <span class="hw-e" data-s="weekly">weekly</span>{{ " " }}
              <span class="hw-e" data-e="days" data-s="weekly">{"days":7}</span>
            </FileRow>
            <ul>
              <li>
                <FileRow
                  path="media/b6054216cad7…"
                  size="32 B"
                  e="summary"
                  s="weekly"
                  :on="at(0, 3)"
                  :fresh="state === 0"
                  :checked="at(2, verified.weekly.media)"
                >
                  summary, application/json
                </FileRow>
              </li>
              <li>
                <FileRow
                  path="media/62d4a3e0b52a…"
                  size="172 B"
                  e="report"
                  s="weekly"
                  :on="at(0, 3)"
                  :fresh="state === 0"
                  :checked="at(2, verified.weekly.media)"
                >
                  report, text/markdown
                </FileRow>
              </li>
            </ul>
          </li>
          <li>
            <FileRow
              path="states/20cf08b9d5d3….json"
              size="7,489 B"
              s="monthly"
              :on="at(0, 4)"
              :fresh="state === 0"
              :checked="at(2, verified.monthly.document)"
            >
              <span class="hw-e" data-s="monthly">monthly</span>{{ " " }}
              <span class="hw-e" data-e="days" data-s="monthly">{"days":30}</span>
            </FileRow>
            <ul>
              <li>
                <FileRow
                  path="media/6c2c651db6d5…"
                  size="34 B"
                  e="summary"
                  s="monthly"
                  :on="at(0, 4)"
                  :fresh="state === 0"
                  :checked="at(2, verified.monthly.media)"
                >
                  summary, application/json
                </FileRow>
              </li>
              <li>
                <FileRow
                  path="media/6ed7e61c366c…"
                  size="175 B"
                  e="report"
                  s="monthly"
                  :on="at(0, 4)"
                  :fresh="state === 0"
                  :checked="at(2, verified.monthly.media)"
                >
                  report, text/markdown
                </FileRow>
              </li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </div>
</template>
