<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download, Loader2, Plus, Trash2 } from '@lucide/vue'
import AppAlert from '@/components/AppAlert.vue'
import AppButton from '@/components/AppButton.vue'
import { api } from '@/api/client'

export interface StarReference {
  pk: number
  bibcode: string
  text: string
  year: string
  url: string
  source: string
}

const props = defineProps<{ references: StarReference[]; starId: number; canEdit: boolean }>()
const emit = defineEmits<{ changed: [] }>()

const filter = ref('')
const newBibcode = ref('')
const adding = ref(false)
const busy = ref(false)
const message = ref('')
const error = ref('')

/** Newest first; the filter matches the bibcode or its readable form (year, journal). */
const shown = computed(() => {
  const needle = filter.value.trim().toLowerCase()
  return [...props.references]
    .sort((a, b) => (b.year || '').localeCompare(a.year || ''))
    .filter((r) => !needle || r.text.toLowerCase().includes(needle) || r.bibcode.toLowerCase().includes(needle))
})

const sources = computed(() => [...new Set(props.references.map((r) => r.source).filter(Boolean))])

async function run(action: () => Promise<{ detail?: string }>) {
  busy.value = true
  message.value = ''
  error.value = ''
  try {
    const res = await action()
    message.value = res.detail ?? ''
    emit('changed')
  } catch (e: unknown) {
    const err = e as { data?: { detail?: string }; message?: string }
    error.value = err.data?.detail ?? err.message ?? 'Request failed'
  } finally {
    busy.value = false
  }
}

function fetchSimbad() {
  return run(() => api(`/api/systems/stars/${props.starId}/references/simbad/`, { method: 'POST' }))
}

async function addReference() {
  const bibcode = newBibcode.value.trim()
  if (!bibcode) return
  await run(() => api(`/api/systems/stars/${props.starId}/references/`, { method: 'POST', body: { bibcode } }))
  if (!error.value) {
    newBibcode.value = ''
    adding.value = false
  }
}

function removeReference(pk: number) {
  return run(() => api(`/api/systems/stars/${props.starId}/references/${pk}/`, { method: 'DELETE' }))
}
</script>

<template>
  <section class="aots-panel-compact min-w-0 flex flex-col">
    <div class="mb-2 flex items-center justify-between gap-2">
      <h2 class="text-sm font-medium">
        References ({{ references.length }})
      </h2>
      <div class="flex items-center gap-1">
        <input
          v-if="references.length > 8"
          v-model="filter"
          type="search"
          class="aots-input text-xs w-40"
          placeholder="Filter (year, journal)"
          aria-label="Filter references"
        >
        <template v-if="canEdit">
          <AppButton
            variant="icon"
            size="sm"
            class="!p-1"
            :disabled="busy"
            title="Fetch the bibliography from SIMBAD"
            @click="fetchSimbad"
          >
            <Loader2
              v-if="busy"
              class="w-3.5 h-3.5 animate-spin"
            />
            <Download
              v-else
              class="w-3.5 h-3.5"
            />
          </AppButton>
          <AppButton
            variant="icon"
            size="sm"
            class="!p-1"
            title="Add a reference by its ADS bibcode"
            @click="adding = !adding"
          >
            <Plus class="w-3.5 h-3.5" />
          </AppButton>
        </template>
      </div>
    </div>
    <AppAlert
      v-if="error"
      kind="error"
      class="mb-2 text-xs"
    >
      {{ error }}
    </AppAlert>
    <AppAlert
      v-else-if="message"
      kind="info"
      class="mb-2 text-xs"
    >
      {{ message }}
    </AppAlert>
    <form
      v-if="adding"
      class="mb-2 flex items-center gap-2"
      @submit.prevent="addReference"
    >
      <input
        v-model="newBibcode"
        class="aots-input text-xs flex-1 font-mono"
        placeholder="ADS bibcode, e.g. 2024A&A...686A.164W"
        aria-label="ADS bibcode"
      >
      <AppButton
        variant="primary"
        size="sm"
        type="submit"
        :disabled="busy || !newBibcode.trim()"
      >
        Add
      </AppButton>
    </form>
    <!-- Two columns, newest first (row by row); long lists scroll inside the card. -->
    <ul
      v-if="references.length"
      class="grid gap-x-8 gap-y-0.5 md:grid-cols-2 max-h-96 overflow-y-auto pr-1 text-xs"
    >
      <li
        v-for="item in shown"
        :key="item.pk"
        class="flex items-baseline justify-between gap-3"
      >
        <a
          :href="item.url"
          target="_blank"
          rel="noopener"
          :title="`ADS: ${item.bibcode}`"
        >{{ item.text }}</a>
        <span class="flex items-center gap-1 min-w-0">
          <span class="font-mono text-aots-muted truncate">{{ item.bibcode }}</span>
          <AppButton
            v-if="canEdit"
            variant="icon-danger"
            class="!p-0.5 shrink-0"
            title="Remove reference"
            :disabled="busy"
            @click="removeReference(item.pk)"
          >
            <Trash2 class="w-3 h-3" />
          </AppButton>
        </span>
      </li>
      <li
        v-if="!shown.length"
        class="text-aots-muted md:col-span-2"
      >
        No match
      </li>
    </ul>
    <p
      v-else
      class="text-xs text-aots-muted"
    >
      No references yet. Fetch them from SIMBAD or add a bibcode.
    </p>
    <p
      v-if="sources.length"
      class="mt-1 text-xs text-aots-muted"
    >
      Sources: {{ sources.join(', ') }} (SIMBAD bibliography). Links open NASA ADS.
    </p>
  </section>
</template>
