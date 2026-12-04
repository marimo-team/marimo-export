<script setup lang="ts">
import { computed } from "vue";

import { pinButton } from "./link";

const props = withDefaults(
  defineProps<{
    /** Names a check other than size and digest, shown beside the mark. */
    check?: string;
    /** True once the file's bytes were checked. */
    checked?: boolean;
    e?: string;
    fresh?: boolean;
    /** Text for the dashed placeholder shown while the file is absent. */
    ghost?: string;
    on?: boolean;
    path: string;
    s?: string;
    size: string;
  }>(),
  { checked: false, fresh: false, on: true },
);

const pin = computed(() =>
  props.on && (props.e !== undefined || props.s !== undefined)
    ? pinButton({ e: props.e, s: props.s })
    : {},
);
</script>

<template>
  <div
    class="hw-filerow"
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
    <span class="hw-filerow__path">{{ path }}</span>
    <span class="hw-filerow__role"><slot /></span>
    <span class="hw-filerow__size">{{ size }}</span>
    <span class="hw-check" :class="{ 'is-on': checked }">
      <span v-if="check !== undefined" class="hw-check__name">{{ check }}</span>
      <span aria-hidden="true">✓</span>
      <span v-if="checked && check === undefined" class="visually-hidden">verified</span>
    </span>
    <span v-if="ghost !== undefined" class="hw-filerow__ghost">{{ ghost }}</span>
  </div>
</template>
