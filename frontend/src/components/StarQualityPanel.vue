<script setup lang="ts">
import { TriangleAlert } from '@lucide/vue'

export interface QualityRow {
  name: string
  label: string
  value: string
  note: string
  warn: boolean
  provenance: string
}

defineProps<{ rows: QualityRow[] }>()
</script>

<template>
  <section class="aots-panel-compact min-w-0">
    <h2 class="text-sm font-medium mb-2">
      Data quality
    </h2>
    <table class="aots-param-table">
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.name"
        >
          <th :title="row.provenance || undefined">
            {{ row.label }}
          </th>
          <td class="font-mono whitespace-nowrap align-top">
            {{ row.value }}
          </td>
          <td class="text-xs align-top">
            <span
              v-if="row.note"
              class="inline-flex items-start gap-1"
              :class="row.warn ? 'text-aots-text' : 'text-aots-muted'"
            >
              <TriangleAlert
                v-if="row.warn"
                class="w-3.5 h-3.5 shrink-0 text-amber-500"
                aria-label="Warning"
              />
              {{ row.note }}
            </span>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
