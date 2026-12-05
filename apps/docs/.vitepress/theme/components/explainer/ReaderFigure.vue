<script setup lang="ts">
import { data as code } from "./snippets.data";
import CodeLines from "./CodeLines.vue";
import Msg from "./Msg.vue";

defineProps<{
  /** Adds the two reads to the calls that open the recording and select a state. */
  reads?: boolean;
}>();

// Each call takes two lines of the snippet and issues one request.
const calls = [
  {
    path: ["recording.json"],
    status: "200 · 981 B",
    check: "manifest validated",
    read: false,
  },
  {
    path: ["states/", "20cf08b9d5d3….json"],
    status: "200 · 7489 B",
    check: "byte length and SHA-256 match the manifest",
    read: false,
  },
  {
    path: ["media/", "6c2c651db6d5…"],
    status: "200 · 34 B",
    check: "byte length and SHA-256 match the state document",
    read: true,
  },
  {
    path: ["media/", "6ed7e61c366c…"],
    status: "200 · 175 B",
    check: "byte length and SHA-256 match the state document",
    read: true,
  },
];
</script>

<template>
  <div class="hw-exchange">
    <div class="hw-ends">
      <span><b>Browser</b></span>
      <span><b>Static files</b></span>
    </div>
    <div
      v-for="(call, index) in calls"
      :key="call.status"
      class="hw-call"
      :class="{ 'hw-later': call.read && !reads }"
    >
      <div class="hw-cell">
        <CodeLines :lines="code.reader.slice(index * 2, index * 2 + 2)" />
      </div>
      <Msg :status="call.status">
        GET /recording/<template v-for="part in call.path" :key="part"><wbr />{{ part }}</template>
        <template #note>
          {{ call.check }} <span class="hw-check" aria-hidden="true">✓</span>
        </template>
      </Msg>
    </div>
  </div>
</template>
