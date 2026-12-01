<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import {
  BookOpen,
  ChartScatter,
  ChartSpline,
  Download,
  Maximize2,
  Pencil,
  Star,
  Trash2,
  Upload,
} from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import AppButton from '@/components/AppButton.vue'
import BokehPlot from '@/components/BokehPlot.vue'
import ExpandablePlot from '@/components/ExpandablePlot.vue'
import SegmentedControl from '@/components/SegmentedControl.vue'
import { api } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { confirmAction } from '@/composables/useConfirm'
import { useThemeStore } from '@/stores/theme'

interface StarRef {
  pk: number
  name: string
}

interface CategoryOption {
  value: string
  label: string
  color: string
}

interface AnalysisParameter {
  pk: number
  cname: string
  display_label: string
  unit: string
  unit_display: string
  rvalue: number
  rerror: number
  /** '± e' or '+u/−l' (asymmetric), rounded like rvalue. */
  error_display: string
  valid: boolean
  /** Held fixed in the fit: no measurement, not used for consensus values. */
  fixed: boolean
}

interface RelatedAnalysis {
  pk: number
  name: string
  detail: string
  category_label: string
  is_current: boolean
}

interface RelatedByCategory {
  pk: number
  star_name: string
  name: string
  is_current: boolean
}

interface FitOption {
  id: string
  label: string
  is_best_fit: boolean
  /** Flagged as bad (ASTRA: its RVs are not used); shown as a note. */
  is_flagged?: boolean
  method: string
  external_id?: string
  uploaded_by?: { pk: number; username: string } | null
  uploaded_on?: string
  can_edit?: boolean
  can_delete?: boolean
}

interface FitParameter {
  cname: string
  display_label: string
  value: number
  error_l: number
  error_u: number
  rvalue: number
  error_display: string
  fixed: boolean
  unit_display: string
}

interface DisplayedParameter {
  key: string
  display_label: string
  value: number
  error: string
  fixed: boolean
  valid: boolean | null
  parameterPk?: number
}

interface RvFitOption {
  id: string
  label: string
  is_best_fit: boolean
  method: string
}

interface ObservationRef {
  pk: number
  hjd: number
  instrument: string
  telescope: string
  passband?: string
}

interface AnalysisDetail {
  pk: number
  name: string
  note: string
  reference: string
  reference_url: string
  fit: boolean
  added_on: string
  added_by: string
  last_modified: string
  modified_by: string
  star: StarRef | Record<string, never>
  category: string
  category_label: string
  category_color: string
  category_source: string
  file_type: string
  parameters: AnalysisParameter[]
  derived_parameters: AnalysisParameter[]
  has_derived_definitions: boolean
  can_edit: boolean
  can_delete: boolean
  file_url: string
  datafile: string
  related_analyses: RelatedAnalysis[]
  related_by_category: RelatedByCategory[]
  rv_fits: RvFitOption[]
  fits: FitOption[]
  can_set_best_fit: boolean
  spectrum: ObservationRef | null
  lightcurve: ObservationRef | null
}

import type { BokehEmbed } from '@/types/bokeh'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const canEdit = computed(() => analysis.value?.can_edit === true)
const canDelete = computed(() => analysis.value?.can_delete === true)
const themeStore = useThemeStore()
const projectSlug = computed(() => route.params.projectSlug as string)
const pk = computed(() => route.params.id as string)

const noteEdit = ref(false)
const noteText = ref('')
const detailsEdit = ref(false)
const nameText = ref('')
const categoryValue = ref('')
const fitValue = ref(true)
const deriveBusy = ref(false)
const deriveMessage = ref('')
const selectedRvFitId = ref('')
const selectedFitId = ref('')
const fitParams = ref<FitParameter[]>([])
const fitActionBusy = ref(false)
const fitFileInput = ref<HTMLInputElement | null>(null)

const displayFits = computed(() => {
  const fits = analysis.value?.fits ?? []
  if (fits.length) return fits
  return (analysis.value?.rv_fits ?? []).map((f) => ({
    ...f,
    uploaded_by: null,
    can_edit: false,
    can_delete: false,
  }))
})

const { data: analysis, refetch } = useQuery({
  queryKey: computed(() => ['analysis', pk.value]),
  queryFn: () => api<AnalysisDetail>(`/api/analysis/analyses/${pk.value}/`),
})

const { data: plots } = useQuery({
  queryKey: computed(() => ['analysis-plots', pk.value, themeStore.mode, selectedFitId.value]),
  queryFn: () => {
    const params = new URLSearchParams({ theme: themeStore.mode })
    const fitId = selectedFitId.value
    if (fitId) params.set('fit_id', fitId)
    return api<Record<string, BokehEmbed>>(
      `/api/analysis/analyses/${pk.value}/plots/?${params}`,
    )
  },
})

/** The best (adopted) fit, also when flagged as bad; else the first unflagged one. */
function defaultFit<T extends { is_best_fit: boolean; is_flagged?: boolean }>(fits: T[]): T {
  return fits.find((f) => f.is_best_fit) ?? fits.find((f) => !f.is_flagged) ?? fits[0]
}

function flaggedNote(fit: { label: string; is_flagged?: boolean }): string {
  return fit.is_flagged && !fit.label.includes('flagged') ? ' · flagged as bad' : ''
}

watch(
  () => route.query.fit_id,
  (fitId) => {
    if (typeof fitId === 'string' && fitId) selectedFitId.value = fitId
  },
  { immediate: true },
)

watch(
  () => displayFits.value,
  (fits) => {
    if (!fits?.length) {
      selectedFitId.value = ''
      selectedRvFitId.value = ''
      return
    }
    if (!selectedFitId.value || !fits.some((f) => f.id === selectedFitId.value)) {
      selectedFitId.value = defaultFit(fits).id
    }
    selectedRvFitId.value = selectedFitId.value
  },
  { immediate: true },
)

watch(selectedFitId, async (fitId) => {
  if (!analysis.value || !fitId || displayFits.value.length <= 1) {
    fitParams.value = []
    return
  }
  const best = displayFits.value.find((f) => f.is_best_fit)
  if (best && fitId === best.id) {
    fitParams.value = []
    return
  }
  try {
    const res = await api<{ parameters: FitParameter[] }>(
      `/api/analysis/analyses/${pk.value}/fit-parameters/?fit_id=${encodeURIComponent(fitId)}`,
    )
    fitParams.value = res.parameters
  } catch {
    fitParams.value = []
  }
})

const displayedParameters = computed((): DisplayedParameter[] => {
  if (fitParams.value.length) {
    return fitParams.value.map((param, idx) => ({
      key: `${param.cname}-${idx}`,
      display_label: param.display_label,
      value: param.rvalue,
      error: param.error_display,
      fixed: param.fixed,
      valid: null,
    }))
  }
  return (analysis.value?.parameters ?? []).map((param) => ({
    key: String(param.pk),
    display_label: param.display_label,
    value: param.rvalue,
    error: param.error_display,
    fixed: param.fixed,
    valid: param.valid,
    parameterPk: param.pk,
  }))
})

const showFitSelector = computed(() => displayFits.value.length > 1)

const { data: categoryOptions } = useQuery({
  queryKey: ['analysis-categories'],
  queryFn: () => api<{ results: CategoryOption[] }>('/api/analysis/categories/'),
})

const star = computed(() => {
  const value = analysis.value?.star
  return value && 'pk' in value && value.pk ? (value as StarRef) : null
})

// The analysis name, unless it only repeats the star and category shown in the
// title (e.g. "Spectral fit — * gam02 And"); "SED fit of X using iminimize" stays.
const subtitleName = computed(() => {
  const a = analysis.value
  const name = a?.name?.trim()
  if (!a || !name) return ''
  let rest = name.toLowerCase()
  for (const part of [star.value?.name, a.category_label]) {
    if (part) rest = rest.split(part.toLowerCase()).join(' ')
  }
  rest = rest.replace(/[—–\-·:,()]|\b(of|for)\b/g, ' ').trim()
  return rest ? name : ''
})

const headerDetails = computed(() => {
  const a = analysis.value
  return Boolean(a && (observationLink.value || a.reference || subtitleName.value || !a.fit))
})

const deriveButtonLabel = computed(() => {
  if (deriveBusy.value) return 'Calculating…'
  if (analysis.value?.derived_parameters.length) return 'Recalculate parameters'
  return 'Calculate additional parameters'
})

const analysisDownloadName = computed(() => {
  const path = analysis.value?.datafile
  if (path) {
    const base = path.split('/').pop()
    if (base) return base
  }
  const name = analysis.value?.name?.trim()
  if (name) return name.endsWith('.h5') || name.endsWith('.hdf5') ? name : `${name}.h5`
  return 'analysis.h5'
})

const histPlotKeys = computed(() => {
  if (!plots.value) return []
  return Object.keys(plots.value).filter((key) => !['fit', 'fit_phase', 'oc'].includes(key))
})

// Related analyses of the star, grouped under their category (order from the API).
const relatedGroups = computed(() => {
  const groups: { label: string; items: RelatedAnalysis[] }[] = []
  for (const item of analysis.value?.related_analyses ?? []) {
    let group = groups.find((g) => g.label === item.category_label)
    if (!group) {
      group = { label: item.category_label, items: [] }
      groups.push(group)
    }
    group.items.push(item)
  }
  return groups
})

// RV curves with a complete orbit can be shown folded on phase (default, as in ASTRA).
const PLOT_VIEWS = [
  { value: 'phase', label: 'Phase' },
  { value: 'time', label: 'Time' },
] as const
const plotView = ref<'phase' | 'time'>('phase')

const fitPlotItem = computed(() => {
  if (plotView.value === 'phase' && plots.value?.fit_phase) return plots.value.fit_phase.item
  return plots.value?.fit?.item ?? null
})

function formatJd(jd: number): string {
  if (!jd || jd < 2_400_000) return ''
  return new Date((jd - 2440587.5) * 86_400_000).toISOString().slice(0, 16).replace('T', ' ')
}

// The observation a fit belongs to (spectral fit → spectrum, LC fit → light curve).
const observationLink = computed(() => {
  const a = analysis.value
  if (a?.spectrum) {
    return {
      kind: 'Spectrum',
      icon: ChartSpline,
      to: `/w/${projectSlug.value}/observations/spectra/${a.spectrum.pk}/`,
      label: [a.spectrum.instrument, formatJd(a.spectrum.hjd)].filter(Boolean).join(' · ') || `#${a.spectrum.pk}`,
    }
  }
  if (a?.lightcurve) {
    return {
      kind: 'Light curve',
      icon: ChartScatter,
      to: `/w/${projectSlug.value}/observations/lightcurves/${a.lightcurve.pk}/`,
      label: a.lightcurve.instrument || a.lightcurve.passband || `#${a.lightcurve.pk}`,
    }
  }
  return null
})

const selectedFit = computed(() => displayFits.value.find((f) => f.id === selectedFitId.value) ?? null)
const expandablePlot = ref<InstanceType<typeof ExpandablePlot> | null>(null)

const fitPlotTitle = computed(() => {
  const category = analysis.value?.category_label ?? 'Analysis'
  return selectedFit.value ? `${category} — ${selectedFit.value.label}` : category
})

watch(analysis, (value) => {
  if (!value) return
  noteText.value = value.note || ''
  nameText.value = value.name || ''
  categoryValue.value = value.category || ''
  fitValue.value = value.fit
}, { immediate: true })

function openNoteEdit() {
  noteText.value = analysis.value?.note || ''
  noteEdit.value = true
}

function openDetailsEdit() {
  nameText.value = analysis.value?.name || ''
  categoryValue.value = analysis.value?.category || ''
  fitValue.value = analysis.value?.fit ?? true
  detailsEdit.value = true
}

async function saveNote() {
  await api(`/api/analysis/analyses/${pk.value}/`, {
    method: 'PATCH',
    body: { note: noteText.value.trim() },
  })
  noteEdit.value = false
  await refetch()
}

async function saveDetails() {
  await api(`/api/analysis/analyses/${pk.value}/`, {
    method: 'PATCH',
    body: {
      name: nameText.value.trim(),
      category: categoryValue.value,
      category_source: 'user',
      fit: fitValue.value,
    },
  })
  detailsEdit.value = false
  await refetch()
}

async function toggleParameterValid(parameterPk: number, valid: boolean) {
  try {
    await api(`/api/analysis/parameters/${parameterPk}/`, {
      method: 'PATCH',
      body: { valid },
    })
    await refetch()
  } catch {
    await refetch()
  }
}

async function deriveParameters() {
  if (!analysis.value?.has_derived_definitions || !analysis.value.can_edit) return
  deriveBusy.value = true
  deriveMessage.value = ''
  try {
    const res = await api<{
      created: number
      updated: number
      failed: string[]
    }>(`/api/analysis/analyses/${pk.value}/derive-parameters/`, { method: 'POST' })
    const parts: string[] = []
    if (res.created) parts.push(`${res.created} created`)
    if (res.updated) parts.push(`${res.updated} updated`)
    if (res.failed.length) parts.push(`failed: ${res.failed.join(', ')}`)
    deriveMessage.value = parts.length ? parts.join('; ') : 'Derived parameters up to date'
    await refetch()
  } catch (e) {
    deriveMessage.value = e instanceof Error ? e.message : String(e)
  } finally {
    deriveBusy.value = false
  }
}

async function remove() {
  if (!(await confirmAction({
    title: 'Delete analysis',
    message: 'Are you sure you want to delete this analysis? This cannot be undone.',
  }))) return
  await api(`/api/analysis/analyses/${pk.value}/`, { method: 'DELETE' })
  router.push(`/w/${projectSlug.value}/analysis/analyses/`)
}

async function setBestFit(fitId: string) {
  if (!analysis.value?.can_set_best_fit) return
  fitActionBusy.value = true
  try {
    await api(`/api/analysis/analyses/${pk.value}/best-fit/`, {
      method: 'POST',
      body: { fit_id: fitId },
    })
    await refetch()
  } finally {
    fitActionBusy.value = false
  }
}

async function deleteFit(fitId: string) {
  if (!(await confirmAction({
    title: 'Delete fit',
    message: 'Remove this fit from the container?',
  }))) return
  fitActionBusy.value = true
  try {
    await api(`/api/analysis/analyses/${pk.value}/fits/${encodeURIComponent(fitId)}/`, {
      method: 'DELETE',
    })
    await refetch()
  } finally {
    fitActionBusy.value = false
  }
}

function triggerFitUpload() {
  fitFileInput.value?.click()
}

async function onFitFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  fitActionBusy.value = true
  try {
    const form = new FormData()
    form.append('datafile', file)
    await api(`/api/analysis/analyses/${pk.value}/fits/`, { method: 'POST', body: form })
    await refetch()
  } finally {
    fitActionBusy.value = false
    input.value = ''
  }
}
</script>

<template>
  <div v-if="analysis" class="flex gap-4 items-start">
    <aside
      v-if="analysis.related_analyses.length || analysis.related_by_category.length"
      class="hidden xl:block w-52 shrink-0 aots-panel-compact text-xs sticky top-20 max-h-[calc(100vh-6rem)] overflow-y-auto space-y-4"
    >
      <div v-if="analysis.related_analyses.length">
        <h2 class="font-medium text-sm mb-2">Related analyses</h2>
        <h3
          v-if="star"
          class="text-aots-muted mb-1"
          :title="'Other analyses for the same star'"
        >
          {{ star.name }}
        </h3>
        <div
          v-for="group in relatedGroups"
          :key="group.label"
          class="mt-2 first:mt-0"
        >
          <h4 class="mb-0.5 px-1 text-[0.7rem] font-semibold uppercase tracking-wide text-aots-muted">
            {{ group.label }}
          </h4>
          <ul class="space-y-0.5">
            <li
              v-for="item in group.items"
              :key="item.pk"
            >
              <RouterLink
                :to="`/w/${projectSlug}/analysis/analyses/${item.pk}/`"
                class="block rounded px-1 py-0.5 hover:bg-aots-surface-muted/60"
                :class="item.is_current ? 'bg-aots-highlight text-aots-brand font-medium' : ''"
                :aria-current="item.is_current ? 'page' : undefined"
              >
                <span class="block truncate" :title="item.name">{{ item.name }}</span>
                <span v-if="item.detail" class="block truncate text-aots-muted" :title="item.detail">
                  {{ item.detail }}
                </span>
              </RouterLink>
            </li>
          </ul>
        </div>
      </div>

      <div v-if="analysis.related_by_category.length">
        <h3
          class="text-aots-muted mb-1"
          :title="'Other analyses in the same category'"
        >
          {{ analysis.category_label }}
        </h3>
        <ul class="space-y-0.5">
          <li v-for="item in analysis.related_by_category" :key="`category-${item.pk}`">
            <RouterLink
              :to="`/w/${projectSlug}/analysis/analyses/${item.pk}/`"
              class="block rounded px-1 py-0.5 hover:bg-aots-surface-muted/60"
              :class="item.is_current ? 'bg-aots-highlight text-aots-brand font-medium' : ''"
              :aria-current="item.is_current ? 'page' : undefined"
            >
              {{ item.star_name }} · {{ item.name }}
            </RouterLink>
          </li>
        </ul>
      </div>
    </aside>

    <div class="flex-1 min-w-0 space-y-4">
      <div class="aots-detail-header">
        <div class="min-w-0 flex-1 space-y-1">
          <h1 class="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-lg font-semibold">
            <span
              class="inline-flex items-center gap-2"
              :class="analysis.category === 'unknown' ? 'text-amber-300' : ''"
            >
              <span
                class="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                :style="{ backgroundColor: analysis.category_color }"
              />
              {{ analysis.category_label }}
            </span>
            <template v-if="star">
              <span
                class="font-normal text-aots-muted"
                aria-hidden="true"
              >·</span>
              <AppButton
                variant="link"
                class="!text-lg font-semibold"
                :to="`/w/${projectSlug}/systems/stars/${star.pk}`"
                title="Open the star"
              >
                {{ star.name }}
              </AppButton>
            </template>
          </h1>

          <div
            v-if="headerDetails"
            class="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-aots-muted"
          >
            <span
              v-if="observationLink"
              class="inline-flex min-w-0 items-center gap-1.5"
            >
              <component
                :is="observationLink.icon"
                class="h-4 w-4 shrink-0"
              />
              {{ observationLink.kind }}:
              <AppButton
                variant="link"
                :to="observationLink.to"
                :title="`Open the ${observationLink.kind.toLowerCase()} this fit belongs to`"
              >
                {{ observationLink.label }}
              </AppButton>
            </span>
            <span
              v-if="analysis.reference"
              class="inline-flex min-w-0 items-center gap-1.5"
            >
              <BookOpen class="h-4 w-4 shrink-0" />
              <AppButton
                variant="link"
                :href="analysis.reference_url"
                target="_blank"
                rel="noopener noreferrer"
              >
                {{ analysis.reference }}
              </AppButton>
            </span>
            <span
              v-if="subtitleName"
              class="truncate"
              :title="analysis.name"
            >{{ subtitleName }}</span>
            <span v-if="!analysis.fit">No model fit</span>
          </div>
        </div>

        <div class="flex shrink-0 items-center gap-1 self-start">
          <AppButton
            v-if="analysis.file_url && auth.isAuthenticated"
            variant="secondary"
            size="sm"
            class="inline-flex items-center gap-1"
            :href="analysis.file_url"
            :download="analysisDownloadName"
            title="Download HDF5 analysis file"
          >
            <Download class="h-3.5 w-3.5" />
            HDF5
          </AppButton>
          <AppButton
            v-if="canEdit"
            variant="icon"
            size="sm"
            class="!p-1.5"
            title="Edit analysis"
            @click="openDetailsEdit"
          >
            <Pencil class="h-4 w-4" />
          </AppButton>
          <AppButton
            v-if="canDelete"
            variant="icon-danger"
            size="sm"
            class="!p-1.5"
            title="Delete analysis"
            @click="remove"
          >
            <Trash2 class="h-4 w-4" />
          </AppButton>
        </div>
      </div>

      <div class="grid gap-4 xl:grid-cols-2">
        <section class="aots-panel-compact space-y-3 min-w-0 overflow-hidden">
          <!-- One toolbar for fit choice, fit actions, plot axis and enlarge. -->
          <div class="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-sm">
            <template v-if="showFitSelector">
              <label
                for="fit-select"
                class="text-aots-muted"
              >Model fit</label>
              <select
                id="fit-select"
                v-model="selectedFitId"
                class="aots-input text-sm min-w-0 max-w-full sm:max-w-[22rem]"
                :title="selectedFit?.method || undefined"
              >
                <option
                  v-for="fit in displayFits"
                  :key="fit.id"
                  :value="fit.id"
                  :title="fit.method || undefined"
                >
                  {{ fit.is_best_fit ? '★ ' : '' }}{{ fit.label }}{{ flaggedNote(fit) }}
                  <template v-if="fit.uploaded_by?.username">
                    — {{ fit.uploaded_by.username }}
                  </template>
                </option>
              </select>
            </template>
            <span
              v-else-if="selectedFit"
              class="text-aots-muted truncate"
              :title="selectedFit.method || undefined"
            >{{ selectedFit.label }}{{ flaggedNote(selectedFit) }}</span>

            <AppButton
              v-if="analysis.can_set_best_fit && selectedFit && !selectedFit.is_best_fit"
              variant="icon"
              size="sm"
              class="!p-1.5"
              title="Mark selected fit as best fit"
              :disabled="fitActionBusy"
              @click="setBestFit(selectedFit.id)"
            >
              <Star class="w-4 h-4" />
            </AppButton>
            <AppButton
              v-if="selectedFit?.can_delete"
              variant="icon-danger"
              size="sm"
              class="!p-1.5"
              title="Delete selected fit"
              :disabled="fitActionBusy"
              @click="deleteFit(selectedFit.id)"
            >
              <Trash2 class="w-4 h-4" />
            </AppButton>
            <template v-if="canEdit">
              <input
                ref="fitFileInput"
                type="file"
                accept=".h5,.hdf5"
                class="hidden"
                @change="onFitFileSelected"
              />
              <AppButton
                variant="icon"
                size="sm"
                class="!p-1.5"
                title="Contribute a fit (HDF5)"
                :disabled="fitActionBusy"
                @click="triggerFitUpload"
              >
                <Upload class="w-4 h-4" />
              </AppButton>
            </template>

            <div class="ml-auto flex items-center gap-2">
              <SegmentedControl
                v-if="plots?.fit_phase"
                v-model="plotView"
                :options="PLOT_VIEWS"
                label="Plot x axis"
              />
              <AppButton
                v-if="fitPlotItem"
                variant="secondary"
                size="sm"
                class="inline-flex items-center gap-1.5"
                title="Show the plot enlarged"
                @click="expandablePlot?.open()"
              >
                <Maximize2 class="w-3.5 h-3.5" />
                Enlarge
              </AppButton>
            </div>
          </div>

          <div
            v-if="fitPlotItem"
            class="w-full max-w-full min-w-0"
          >
            <ExpandablePlot
              ref="expandablePlot"
              compact
              :item="fitPlotItem"
              :title="fitPlotTitle"
            >
              <template
                v-if="plots?.fit_phase"
                #controls
              >
                <SegmentedControl
                  v-model="plotView"
                  :options="PLOT_VIEWS"
                  label="Plot x axis"
                />
              </template>
            </ExpandablePlot>
          </div>
          <div v-if="plots?.oc" class="w-full max-w-full min-w-0">
            <BokehPlot compact :item="plots.oc.item" />
          </div>
        </section>

        <div class="space-y-4 min-w-0">
          <section class="aots-panel-compact">
            <h2 class="text-sm font-medium mb-2">Parameters</h2>
            <div class="overflow-x-auto">
              <table class="aots-param-table">
                <thead>
                  <tr>
                    <th>Parameter</th>
                    <th>Value</th>
                    <th>Error</th>
                    <th>Valid</th>
                  </tr>
                </thead>
                <tbody class="font-mono">
                  <tr v-if="!displayedParameters.length">
                    <td colspan="4" class="text-aots-muted">No data available</td>
                  </tr>
                  <tr v-for="param in displayedParameters" :key="param.key">
                    <th class="font-normal text-aots">
                      {{ param.display_label }}
                    </th>
                    <td>{{ param.value }}</td>
                    <td
                      v-if="param.fixed"
                      class="italic text-aots-muted"
                      title="Held fixed in the fit: not a measurement, not used for consensus values"
                    >
                      {{ param.error }}
                    </td>
                    <td v-else>{{ param.error }}</td>
                    <td>
                      <input
                        v-if="param.parameterPk != null && param.valid != null"
                        type="checkbox"
                        class="accent-aots"
                        :checked="param.valid"
                        :disabled="!canEdit"
                        @change="toggleParameterValid(param.parameterPk, ($event.target as HTMLInputElement).checked)"
                      />
                      <span v-else class="text-aots-muted">—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section v-if="analysis.has_derived_definitions" class="aots-panel-compact">
            <div class="flex items-center justify-between gap-2 mb-2">
              <h2 class="text-sm font-medium m-0">Derived parameters</h2>
              <AppButton
                v-if="canEdit && star"
                variant="secondary"
                size="sm"
                :disabled="deriveBusy"
                @click="deriveParameters"
              >
                {{ deriveButtonLabel }}
              </AppButton>
            </div>
            <p v-if="deriveMessage" class="text-xs text-aots-muted mb-2">{{ deriveMessage }}</p>
            <p class="text-xs text-aots-faint-extra mb-2">
              Star-level averages for this category (not stored on the analysis file itself).
            </p>
            <div class="overflow-x-auto">
              <table class="aots-param-table">
                <thead>
                  <tr>
                    <th>Parameter</th>
                    <th>Value</th>
                    <th>Error</th>
                  </tr>
                </thead>
                <tbody class="font-mono">
                  <tr v-if="!analysis.derived_parameters.length">
                    <td colspan="3" class="text-aots-muted">
                      Not calculated yet
                      <template v-if="canEdit"> — use the button above</template>
                    </td>
                  </tr>
                  <tr v-for="param in analysis.derived_parameters" :key="param.pk">
                    <th class="font-normal text-aots">
                      {{ param.display_label }}
                    </th>
                    <td>{{ param.rvalue }}</td>
                    <td>{{ param.error_display }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section class="aots-panel-compact relative">
            <h2 class="text-sm font-medium mb-2">Notes</h2>
            <AppButton
              v-if="canEdit"
              variant="icon"
              class="absolute top-2 right-2"
              title="Edit note"
              @click="openNoteEdit"
            >
              <Pencil class="w-4 h-4" />
            </AppButton>
            <div class="text-sm text-aots whitespace-pre-wrap pr-8">
              {{ analysis.note || '—' }}
            </div>
          </section>

          <section class="aots-panel-compact">
            <h2 class="text-sm font-medium mb-2">Meta data</h2>
            <table class="aots-kv-table">
              <tbody>
                <tr>
                  <th>Added by</th>
                  <td>{{ analysis.added_by }}</td>
                </tr>
                <tr>
                  <th>Added on</th>
                  <td>{{ analysis.added_on }}</td>
                </tr>
                <tr>
                  <th>Last modified</th>
                  <td>{{ analysis.last_modified }}</td>
                </tr>
                <tr>
                  <th>Modified by</th>
                  <td>{{ analysis.modified_by }}</td>
                </tr>
                <tr v-if="analysis.file_type">
                  <th>File type</th>
                  <td>{{ analysis.file_type }}</td>
                </tr>
              </tbody>
            </table>
          </section>
        </div>
      </div>

      <section v-if="histPlotKeys.length" class="space-y-4">
        <h2 class="text-sm font-medium">Parameter distribution</h2>
        <div class="grid gap-4 lg:grid-cols-2">
          <div
            v-for="key in histPlotKeys"
            :key="key"
            class="aots-panel-compact min-w-0 overflow-hidden"
          >
            <div class="w-full max-w-full min-w-0">
              <BokehPlot
                v-if="plots?.[key]"
                compact
                :item="plots[key].item"
              />
            </div>
          </div>
        </div>
      </section>
    </div>

    <dialog
      v-if="noteEdit"
      open
      class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
      @click.self="noteEdit = false"
    >
      <div class="aots-panel w-full max-w-lg">
        <h3 class="font-medium mb-3">Edit notes</h3>
        <textarea v-model="noteText" rows="5" class="aots-field w-full font-mono text-sm" />
        <div class="flex gap-2 mt-4">
          <AppButton variant="primary" @click="saveNote">Update</AppButton>
          <AppButton variant="ghost" @click="noteEdit = false">Cancel</AppButton>
        </div>
      </div>
    </dialog>

    <dialog
      v-if="detailsEdit"
      open
      class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
      @click.self="detailsEdit = false"
    >
      <div class="aots-panel w-full max-w-lg space-y-4">
        <h3 class="font-medium">Edit analysis</h3>
        <label class="block space-y-1">
          <span class="text-sm text-aots-muted">Name</span>
          <textarea v-model="nameText" rows="2" class="aots-field w-full font-mono text-sm" />
        </label>
        <label class="block space-y-1">
          <span class="text-sm text-aots-muted">Category</span>
          <select v-model="categoryValue" class="aots-select w-full">
            <option
              v-for="option in categoryOptions?.results ?? []"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </option>
          </select>
        </label>
        <label class="flex items-center gap-2 text-sm cursor-pointer">
          <input v-model="fitValue" type="checkbox" class="accent-aots" />
          <span>Fit (analysis contains fit results)</span>
        </label>
        <div class="flex gap-2">
          <AppButton variant="primary" @click="saveDetails">Update</AppButton>
          <AppButton variant="ghost" @click="detailsEdit = false">Cancel</AppButton>
        </div>
      </div>
    </dialog>
  </div>
</template>
