<script setup lang="ts">
import MoSlider from "./MoSlider.vue";
import Msg from "./Msg.vue";
</script>

<template>
  <div class="hw-stack">
    <div class="hw-cell">
      <div class="hw-cell__out"><MoSlider :from="7" :value="30" /></div>
    </div>
    <div class="hw-exchange">
      <div class="hw-ends">
        <span>Client <b>marimo-export</b></span>
        <span>Host <b>marimo</b></span>
      </div>
      <Msg status="401">POST /api/kernel/<wbr />set_ui_element_value</Msg>
      <Msg status="200">
        GET /
        <template #note>the editor page, which carries its server token</template>
      </Msg>
      <Msg status="200">
        POST /api/kernel/<wbr />set_ui_element_value
        <template #note> {"objectIds":["MJUe-0"],"values":[30]} answers {"success":true} </template>
      </Msg>
    </div>
  </div>
</template>
