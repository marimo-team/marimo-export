<script setup lang="ts">
import { data as code } from "./snippets.data";
import CodeLines from "./CodeLines.vue";
</script>

<template>
  <div class="hw-stack">
    <div class="hw-filename">report.plan.yaml</div>
    <div class="hw-cell"><CodeLines :lines="code.plan" /></div>
    <table class="hw-table">
      <thead>
        <tr>
          <th scope="col">State</th>
          <th scope="col">Input vector</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">weekly</th>
          <td>{"days":7} <span class="hw-dim">the baseline</span></td>
        </tr>
        <tr>
          <th scope="row">monthly</th>
          <td>{"days":30}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
