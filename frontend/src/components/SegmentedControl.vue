<script setup lang="ts" generic="T extends string">
defineProps<{
  options: readonly { value: T; label: string }[]
  label: string
}>()

const model = defineModel<T>({ required: true })
</script>

<template>
  <div
    class="inline-flex overflow-hidden rounded-md border border-aots text-xs"
    role="group"
    :aria-label="label"
  >
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      class="px-2.5 py-1 transition-colors"
      :class="model === option.value ? 'bg-aots-nav-active text-aots-strong' : 'text-aots-muted hover:bg-aots-nav'"
      :aria-pressed="model === option.value"
      @click="model = option.value"
    >
      {{ option.label }}
    </button>
  </div>
</template>
