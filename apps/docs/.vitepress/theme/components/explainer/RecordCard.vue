<script setup lang="ts">
withDefaults(
  defineProps<{
    badge?: string;
    /** Reserves room for the mark that `checked` shows. */
    checkable?: boolean;
    /** Marks a file whose size and digest were checked. */
    checked?: boolean;
    /** Names a check other than size and digest, shown in place of the mark. */
    check?: string;
    /** Keeps the body on one line. */
    clip?: boolean;
    /** Highlights the record a step changes. */
    fresh?: boolean;
    /** Text for the dashed placeholder shown while the record is absent. */
    ghost?: string;
    id: string;
    kind: string;
    on?: boolean;
    /** Puts a long id on its own line under the kind. */
    stacked?: boolean;
  }>(),
  { checkable: false, checked: false, clip: false, fresh: false, on: true, stacked: false },
);
</script>

<template>
  <div
    class="hw-card"
    :class="{
      'is-off': !on,
      'is-fresh': fresh && on,
      'has-ghost': ghost !== undefined,
      'hw-card--stacked': stacked,
    }"
  >
    <div class="hw-card__head">
      <span class="hw-card__name">
        <span class="hw-card__kind">{{ kind }}</span>
        <span class="hw-card__id">{{ id }}</span>
      </span>
      <span v-if="badge !== undefined || checkable" class="hw-card__marks">
        <span v-if="badge !== undefined" class="hw-card__badge">{{ badge }}</span>
        <span
          v-if="checkable"
          class="hw-card__check hw-in"
          :class="{ 'is-on': checked, 'hw-card__check--named': check !== undefined }"
        >
          <span v-if="check !== undefined" :aria-hidden="!checked">{{ check }}</span>
          <template v-else>
            <span aria-hidden="true">✓</span>
            <span v-if="checked" class="visually-hidden">verified</span>
          </template>
        </span>
      </span>
    </div>
    <div v-if="$slots.default" class="hw-card__body" :class="{ 'hw-card__body--clip': clip }">
      <slot />
    </div>
    <span v-if="ghost !== undefined" class="hw-card__ghost">{{ ghost }}</span>
  </div>
</template>
