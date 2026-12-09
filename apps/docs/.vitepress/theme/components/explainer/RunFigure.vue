<script setup lang="ts">
import Msg from "./Msg.vue";
</script>

<template>
  <div class="hw-exchange">
    <div class="hw-ends">
      <span>Client <b>marimo-export</b></span>
      <span>Host <b>marimo</b></span>
    </div>
    <Msg status="200">
      GET B/events?kinds=run
      <template #note>a stream, opened before the command</template>
    </Msg>
    <Msg status="202">
      POST B/runtime/runs
      <template #note>run all four cells</template>
    </Msg>
    <Msg dir="in">run queued</Msg>
    <Msg dir="in">run running</Msg>
    <Msg dir="in">run completed, outcome succeeded</Msg>
  </div>
</template>
