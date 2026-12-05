<script setup lang="ts">
import EntityRef from "./EntityRef.vue";

defineProps<{
  /** Sets the revisions of the `weekly` state beside those of `monthly`. */
  compare?: boolean;
}>();

const variables = [
  {
    name: "days",
    preview: "7",
    weekly: ["1f8bcbdf", "0"],
    monthly: ["1f8bcbdf", "1"],
  },
  {
    name: "summary",
    preview: "{'days': 7, 'label': 'Last 7 days'}",
    weekly: ["e282c062", "0"],
    monthly: ["48cb3e95", "0"],
  },
  {
    name: "report",
    preview: '<span class="markdown prose …',
    weekly: ["48040621", "0"],
    monthly: ["4e478913", "0"],
  },
];
</script>

<template>
  <table class="hw-table">
    <thead>
      <tr>
        <th scope="col">Variable</th>
        <th v-if="!compare" scope="col">Preview</th>
        <th scope="col">{{ compare ? "Revision at weekly" : "Revision" }}</th>
        <th v-if="compare" scope="col">Revision at monthly</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="variable in variables" :key="variable.name">
        <th scope="row">
          <EntityRef :e="variable.name">{{ variable.name }}</EntityRef>
        </th>
        <td v-if="!compare">{{ variable.preview }}</td>
        <td class="hw-nowrap">{{ variable.weekly[0] }} · {{ variable.weekly[1] }}</td>
        <td v-if="compare" class="hw-nowrap">
          <component :is="variable.monthly[0] === variable.weekly[0] ? 'span' : 'b'">{{
            variable.monthly[0]
          }}</component>
          ·
          <component :is="variable.monthly[1] === variable.weekly[1] ? 'span' : 'b'">{{
            variable.monthly[1]
          }}</component>
        </td>
      </tr>
    </tbody>
  </table>
</template>
