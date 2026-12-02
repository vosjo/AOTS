<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { computed } from 'vue'
import BokehPlot from '@/components/BokehPlot.vue'
import { api } from '@/api/client'
import { useThemeStore } from '@/stores/theme'
import type { BokehEmbed } from '@/types/bokeh'

export interface AbundanceCell {
  x_h: number
  limit: number
  fixed: boolean
  display: string
  log_n: string
  provenance: string
}

export interface StarAbundances {
  components: Array<{ key: string; label: string }>
  rows: Array<{ element: string; z: number; cells: Record<string, AbundanceCell> }>
}

const props = defineProps<{ starId: number; abundances: StarAbundances }>()
const themeStore = useThemeStore()

const { data: plot } = useQuery({
  queryKey: computed(() => ['star-abundances', props.starId, themeStore.mode]),
  queryFn: () => api<BokehEmbed>(`/api/systems/stars/${props.starId}/abundances/?theme=${themeStore.mode}`),
})

function cellTitle(cell: AbundanceCell): string {
  return [`log n/n_tot ${cell.log_n}`, cell.provenance].filter(Boolean).join(' · ')
}
</script>

<template>
  <section class="aots-panel-compact min-w-0">
    <h2 class="text-sm font-medium mb-1">
      Element abundances
    </h2>
    <p class="text-xs text-aots-muted mb-2">
      [X/H] relative to the solar values of the model grids (dashed line).
      ▼ upper limit (lines not detected), ▲ lower limit, hollow = held fixed in the fit.
    </p>
    <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] items-start">
      <div class="max-h-80 overflow-y-auto pr-1">
        <table class="aots-param-table">
          <thead>
            <tr>
              <th>Element</th>
              <th
                v-for="comp in abundances.components"
                :key="comp.key"
              >
                {{ comp.label }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in abundances.rows"
              :key="row.element"
            >
              <th>{{ row.element }}</th>
              <td
                v-for="comp in abundances.components"
                :key="comp.key"
                class="font-mono whitespace-nowrap"
                :class="{ 'text-aots-muted': row.cells[comp.key]?.fixed || row.cells[comp.key]?.limit }"
                :title="row.cells[comp.key] ? cellTitle(row.cells[comp.key]) : undefined"
              >
                {{ row.cells[comp.key]?.display ?? '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <BokehPlot
        v-if="plot"
        compact
        :item="plot.item"
      />
    </div>
  </section>
</template>
