<script setup lang="ts">
export interface KinematicsRow {
  name: string
  label: string
  unit_display: string
  value: string
  provenance?: string
}

export interface StarKinematics {
  velocity: KinematicsRow[]
  position: KinematicsRow[]
  populations: KinematicsRow[]
}

defineProps<{ kinematics: StarKinematics }>()
</script>

<template>
  <section class="aots-panel-compact min-w-0">
    <h2 class="text-sm font-medium mb-1">
      Kinematics
    </h2>
    <p class="text-xs text-aots-muted mb-2">
      Heliocentric UVW (U towards the Galactic centre, no LSR correction), galactocentric XYZ.
    </p>
    <div class="grid gap-x-6 gap-y-2 sm:grid-cols-2">
      <table
        v-for="group in [kinematics.velocity, kinematics.position, kinematics.populations].filter((g) => g.length)"
        :key="group[0].name"
        class="aots-param-table"
      >
        <tbody>
          <tr
            v-for="row in group"
            :key="row.name"
          >
            <th :title="row.provenance || undefined">
              {{ row.label }}
            </th>
            <td class="font-mono whitespace-nowrap">
              {{ row.value }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
