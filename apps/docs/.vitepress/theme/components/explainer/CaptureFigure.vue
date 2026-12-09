<script setup lang="ts">
import EntityRef from "./EntityRef.vue";

defineProps<{
  /** Adds the second snapshot and the staged state document. */
  staged?: boolean;
}>();
</script>

<template>
  <table class="hw-table hw-table--steps">
    <thead>
      <tr>
        <th scope="col" class="hw-nowrap">State <span class="hw-table__subject">weekly</span></th>
        <th scope="col">Request</th>
        <th scope="col">Result</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <th scope="row">inputs</th>
        <td class="hw-dim">no write</td>
        <td>{"days":7}</td>
      </tr>
      <tr>
        <th scope="row">snapshot</th>
        <td>GET B/events</td>
        <td>17 records kept</td>
      </tr>
      <tr>
        <th scope="row"><EntityRef e="summary">summary</EntityRef></th>
        <td>POST B/runtime/execute</td>
        <td>32 B application/json</td>
      </tr>
      <tr>
        <th scope="row"><EntityRef e="report">report</EntityRef></th>
        <td>POST B/runtime/execute</td>
        <td>172 B text/markdown</td>
      </tr>
      <tr :class="{ 'hw-later': !staged }">
        <th scope="row">snapshot</th>
        <td>GET B/events</td>
        <td>the same 17 records <span class="hw-check" aria-hidden="true">✓</span></td>
      </tr>
      <tr :class="{ 'hw-later': !staged }">
        <th scope="row">document</th>
        <td class="hw-dim">staged</td>
        <td>7,077 B · 3660c7f1c3b0</td>
      </tr>
    </tbody>
  </table>
</template>
