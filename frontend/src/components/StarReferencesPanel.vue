<script setup lang="ts">
import { computed, ref } from 'vue'

export interface StarReference {
  pk: number
  bibcode: string
  text: string
  year: string
  url: string
  source: string
}

const props = defineProps<{ references: StarReference[] }>()

const filter = ref('')

/** Newest first; the filter matches the bibcode or its readable form (year, journal). */
const shown = computed(() => {
  const needle = filter.value.trim().toLowerCase()
  return [...props.references]
    .sort((a, b) => (b.year || '').localeCompare(a.year || ''))
    .filter((ref) => !needle || ref.text.toLowerCase().includes(needle) || ref.bibcode.toLowerCase().includes(needle))
})
</script>

<template>
  <section class="aots-panel-compact min-w-0 flex flex-col">
    <div class="mb-2 flex items-center justify-between gap-2">
      <h2 class="text-sm font-medium">
        References ({{ references.length }})
      </h2>
      <input
        v-if="references.length > 8"
        v-model="filter"
        type="search"
        class="aots-input text-xs w-40"
        placeholder="Filter (year, journal)"
        aria-label="Filter references"
      >
    </div>
    <ul class="max-h-56 overflow-y-auto pr-1 text-xs space-y-0.5">
      <li
        v-for="ref in shown"
        :key="ref.pk"
        class="flex items-baseline justify-between gap-3"
      >
        <a
          :href="ref.url"
          target="_blank"
          rel="noopener"
          :title="`ADS: ${ref.bibcode}`"
        >{{ ref.text }}</a>
        <span class="font-mono text-aots-muted truncate">{{ ref.bibcode }}</span>
      </li>
      <li
        v-if="!shown.length"
        class="text-aots-muted"
      >
        No match
      </li>
    </ul>
    <p
      v-if="references.some((ref) => ref.source)"
      class="mt-1 text-xs text-aots-muted"
    >
      From the SIMBAD bibliography (via ASTRA). Links open NASA ADS.
    </p>
  </section>
</template>
