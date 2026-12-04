<script setup lang="ts">
import EntityRef from "./EntityRef.vue";

const reads = [
  {
    name: "summary",
    form: "a data read",
    accept: '["application/json"]',
    encoder: "represent() encodes the dict as JSON",
    media: "application/json, 32 B",
    bytes: '{"days":7,"label":"Last 7 days"}',
  },
  {
    name: "report",
    form: "a display read",
    accept: "[]",
    encoder: "marimo formats the object",
    media: "text/markdown, 172 B",
    bytes: '<span class="markdown prose …',
  },
];
</script>

<template>
  <div class="hw-pair">
    <table v-for="read in reads" :key="read.name" class="hw-table">
      <thead>
        <tr>
          <th scope="col" colspan="2">
            <EntityRef :e="read.name">{{ read.name }}</EntityRef> {{ read.form }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">accept</th>
          <td>{{ read.accept }}</td>
        </tr>
        <tr>
          <th scope="row">runtime</th>
          <td>{{ read.encoder }}</td>
        </tr>
        <tr>
          <th scope="row">media</th>
          <td>{{ read.media }}</td>
        </tr>
        <tr>
          <th scope="row">bytes</th>
          <td>{{ read.bytes }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
