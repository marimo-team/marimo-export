<script setup lang="ts">
import { computed } from "vue";

import EntityLegend from "./EntityLegend.vue";
import "./explainer.css";
import { flowNodes } from "./flow";
import type { FlowNodeId } from "./flow";

const props = withDefaults(
  defineProps<{
    /** The nodes the current step involves. Leave it out to mark none. */
    at?: ReadonlyArray<FlowNodeId>;
    /** Shows each node's name and job. The compact form is a single rail. */
    full?: boolean;
  }>(),
  { full: false },
);

const isAt = (id: FlowNodeId | undefined): boolean =>
  id !== undefined && (props.at?.includes(id) ?? false);
const label = computed(() => {
  const names = flowNodes.filter((node) => isAt(node.id)).map((node) => node.label);
  return names.length === 0
    ? "The flow of one recording"
    : `This step in the flow: ${names.join(" and ")}`;
});
</script>

<template>
  <div class="hw-map" :class="{ 'hw-map--full': full }">
    <ol class="hw-map__nodes" :aria-label="label">
      <li
        v-for="(node, index) in flowNodes"
        :key="node.id"
        class="hw-map__node"
        :class="{
          'is-at': isAt(node.id),
          'is-linked': isAt(node.id) && isAt(flowNodes[index + 1]?.id),
        }"
      >
        <span class="hw-map__top">
          <span class="hw-map__dot" aria-hidden="true" />
          <span class="hw-map__label">{{ node.label }}</span>
          <span v-if="node.edge !== undefined" class="hw-map__edge">
            <span v-if="full" class="hw-map__verb">{{ node.edge }}</span>
          </span>
        </span>
        <template v-if="full">
          <code class="hw-map__name">{{ node.name }}</code>
          <span v-if="node.id === 'notebook'" class="hw-map__role">
            Defines the <span class="hw-e" data-e="days">days</span> slider, the
            <span class="hw-e" data-e="summary">summary</span> dictionary, and the
            <span class="hw-e" data-e="report">report</span>.
          </span>
          <span v-else-if="node.id === 'host'" class="hw-map__role">
            Runs the notebook and serves its records over Host Protocol v1.
          </span>
          <span v-else-if="node.id === 'client'" class="hw-map__role">
            Sets inputs, reads each value in the runtime, and stages every state.
          </span>
          <span v-else-if="node.id === 'recording'" class="hw-map__role">
            Holds one manifest, with state documents and media named by SHA-256.
          </span>
          <span v-else class="hw-map__role">
            Verifies and decodes the files in a browser, with no host.
          </span>
        </template>
      </li>
    </ol>
    <EntityLegend v-if="full" />
  </div>
</template>
