<script setup lang="ts">
import { TriangleAlert } from '@lucide/vue'

export interface StarTracks {
  rows: Array<{ name: string; label: string; value: string }>
  family: string
  plane: string
  inputs: string
  stale: boolean
  bounded: string
  frac_post_ehb: number | null
}

defineProps<{ tracks: StarTracks }>()
</script>

<template>
  <section class="aots-panel-compact min-w-0">
    <h2 class="text-sm font-medium mb-1">
      Evolutionary tracks
    </h2>
    <p class="text-xs text-aots-muted mb-2">
      Adopted ASTRA track fit<template v-if="tracks.family">
        · {{ tracks.family }}
      </template><template v-if="tracks.plane">
        · {{ tracks.plane }}
      </template><template v-if="tracks.inputs">
        · from {{ tracks.inputs }}
      </template>
    </p>
    <p
      v-if="tracks.stale"
      class="mb-2 inline-flex items-start gap-1 text-xs"
    >
      <TriangleAlert
        class="w-3.5 h-3.5 shrink-0 text-amber-500"
        aria-label="Warning"
      />
      Stale: Teff, log g, L or R changed since this fit.
    </p>
    <table class="aots-param-table">
      <tbody>
        <tr
          v-for="row in tracks.rows"
          :key="row.name"
        >
          <th>{{ row.label }}</th>
          <td class="font-mono whitespace-nowrap">
            {{ row.value }}
          </td>
        </tr>
        <tr v-if="tracks.frac_post_ehb != null">
          <th>Post-EHB fraction of the posterior</th>
          <td class="font-mono whitespace-nowrap">
            {{ (100 * tracks.frac_post_ehb).toFixed(0) }} %
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
