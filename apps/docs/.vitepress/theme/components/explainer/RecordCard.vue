<script setup lang="ts">
import { computed } from "vue";

import { pinButton } from "./link";

const props = withDefaults(
  defineProps<{
    /** The record's state, such as `ready` or `queued`. */
    badge?: string;
    /** The entity the record belongs to. */
    e?: string;
    /** Highlights the record a step changes. */
    fresh?: boolean;
    /** Text for the dashed placeholder shown while the record is absent. */
    ghost?: string;
    kind: string;
    name: string;
    on?: boolean;
    /** The variable's revision: an execution id prefix and an update count. */
    rev?: string;
    s?: string;
  }>(),
  { fresh: false, on: true },
);

const pin = computed(() =>
  props.on && props.e !== undefined ? pinButton({ e: props.e, s: props.s }) : {},
);
</script>

<template>
  <div
    class="hw-rec"
    :class="{
      'is-off': !on,
      'is-fresh': fresh && on,
      'has-ghost': ghost !== undefined,
      'hw-eb': e !== undefined,
    }"
    :data-e="e"
    :data-s="s"
    v-bind="pin"
  >
    <div class="hw-rec__head">
      <span class="hw-rec__kind">{{ kind }}</span>
      <span class="hw-rec__name">{{ name }}</span>
      <span v-if="rev !== undefined" :key="rev" class="hw-rev">
        <span class="visually-hidden">revision </span>{{ rev }}
      </span>
      <span v-if="badge !== undefined" :key="badge" class="hw-badge">{{ badge }}</span>
    </div>
    <div v-if="$slots.default" class="hw-rec__body">
      <slot />
    </div>
    <span v-if="ghost !== undefined" class="hw-rec__ghost">{{ ghost }}</span>
  </div>
</template>
