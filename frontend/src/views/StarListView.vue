<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { Plus, Menu } from '@lucide/vue'
import DataTablePage from '@/components/DataTablePage.vue'
import AppAlert from '@/components/AppAlert.vue'
import AppButton from '@/components/AppButton.vue'
import ListFilterPanel from '@/components/ListFilterPanel.vue'
import SystemsSectionNav from '@/components/SystemsSectionNav.vue'
import BulkDownloadProgress from '@/components/BulkDownloadProgress.vue'
import { saveCarryOver } from '@/composables/useCarryOver'
import { useDataTablePage } from '@/composables/useDataTablePage'
import { useEmptyTableMessage } from '@/composables/useEmptyTableMessage'
import { useGaiaFetch } from '@/composables/useGaiaFetch'
import { useSimbadAliasesFetch } from '@/composables/useSimbadAliasesFetch'
import { useTessFetch } from '@/composables/useTessFetch'
import { useVizierPhotometryFetch } from '@/composables/useVizierPhotometryFetch'
import { useAstraExport } from '@/composables/useAstraExport'
import { confirmAction } from '@/composables/useConfirm'
import { useSimbadResolve } from '@/composables/useSimbadResolve'
import { api, formatApiError, type PaginatedResponse } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { useProjectStore } from '@/stores/project'
import { useProjectPermissions } from '@/composables/useProjectPermissions'
import type { AlertKind } from '@/utils/alertStyles'

interface TagRef {
  pk: number
  name: string
  color: string
  description?: string
}

interface AnalysisBadge {
  name: string
  color: string
  href: string
}

interface StarRow {
  pk: number
  name: string
  ra_hms: string
  dec_dms: string
  classification: string
  classification_type: string
  classification_type_display: string
  observing_status: string
  observing_status_display: string
  nphot: number
  nspec: number
  nlc: number
  name_match_basis?: 'name' | 'alias' | null
  matched_alias?: string | null
  analyses: AnalysisBadge[]
  tags: TagRef[]
}

function analysisInitial(name: string) {
  return name.charAt(0) || '?'
}

const STATUS_OPTIONS = [
  { value: 'FI', label: 'Finished' },
  { value: 'ON', label: 'Ongoing' },
  { value: 'RE', label: 'Rejected' },
  { value: 'NE', label: 'New' },
] as const

const TYPE_OPTIONS = [
  { value: 'PH', label: 'Photometric' },
  { value: 'SP', label: 'Spectroscopic' },
] as const

const STATUS_COLORS: Record<string, string> = {
  NE: 'bg-sky-400',
  ON: 'bg-amber-400',
  FI: 'bg-emerald-400',
  RE: 'bg-red-400',
}

const emptyFilters = () => ({
  name: '',
  coordinates: '',
  ra: '',
  dec: '',
  classification: '',
  classification_type: [] as string[],
  status: [] as string[],
  tags: [] as string[],
  mag_min: '',
  mag_max: '',
  nphot_min: '',
  nphot_max: '',
  nspec_min: '',
  nspec_max: '',
  nlc_min: '',
  nlc_max: '',
})

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const { canAdd } = useProjectPermissions()
const projectStore = useProjectStore()
const gaiaFetch = useGaiaFetch()
const tessFetch = useTessFetch()
const simbadAliasesFetch = useSimbadAliasesFetch()
const vizierPhotometryFetch = useVizierPhotometryFetch()
const astraExport = useAstraExport()
const gaiaSummaryMessage = ref('')
const listActionError = ref('')
const tessSummaryMessage = ref('')
const simbadSummaryMessage = ref('')
const vizierSummaryMessage = ref('')
const projectSlug = computed(() => route.params.projectSlug as string)
const filterOpen = ref(false)
const mobileActionsOpen = ref(false)
const filters = ref(emptyFilters())

function nameMatchHint(row: StarRow): string | null {
  if (!filters.value.name.trim() || !row.name_match_basis) return null
  if (row.name_match_basis === 'alias' && row.matched_alias) {
    return `via alias: ${row.matched_alias}`
  }
  if (row.name_match_basis === 'name') {
    return 'via name'
  }
  return null
}

const { query, page, pageSize, selected, toggleRow, toggleAll, clearSelection } = useDataTablePage<StarRow>({
  endpoint: '/api/systems/stars/',
  projectSlug,
  filters,
})
const rows = computed(() => query.data.value?.results ?? [])
const selectedIds = computed(() => [...selected.value])
const { emptyMessage } = useEmptyTableMessage({ query, filters, entity: 'systems' })

const { data: allTags } = useQuery({
  queryKey: computed(() => ['tags', projectStore.currentProject?.pk]),
  queryFn: () =>
    api<{ results: TagRef[] }>(
      `/api/systems/tags/?project=${projectStore.currentProject!.pk}&page_size=500`,
    ),
  enabled: computed(() => !!projectStore.currentProject),
})

const tagDialog = ref(false)
const statusDialog = ref(false)
const gaiaDialog = ref(false)
const gaiaDialogMode = ref<'selected' | 'all'>('selected')
const tessDialog = ref(false)
const tessDialogMode = ref<'selected' | 'all'>('selected')
const simbadDialog = ref(false)
const simbadDialogMode = ref<'selected' | 'all'>('selected')
const vizierDialog = ref(false)
const vizierDialogMode = ref<'selected' | 'all'>('selected')
const astraExportDialog = ref(false)
const astraExportError = ref('')
const projectStarCount = ref<number | null>(null)
const addDialog = ref(false)
const selectedTagIds = ref<number[]>([])
const newStatus = ref('')
const statusError = ref('')
const tagError = ref('')
const addError = ref('')
const addErrorKind = ref<AlertKind>('error')
const addBusy = ref(false)
const csvFile = ref<FileList | null>(null)
/** Gaia release of the CSV's Gaia columns (a gaia_release column overrides it per row). */
const csvGaiaRelease = ref<'DR4' | 'DR3'>('DR4')

const addForm = ref({
  name: '',
  ra: '',
  dec: '',
  classification: '',
  classification_type: 'PH',
  get_simbad: false,
  tag_ids: [] as number[],
})

const {
  simbadResolving,
  simbadMessage,
  simbadAmbiguous,
  resetSimbadResolveState,
  selectSimbadMatch,
  resolveSimbadName,
} = useSimbadResolve(addForm)

function clearFilters() {
  filters.value = emptyFilters()
}

function toggleFilterArray(key: 'classification_type' | 'status' | 'tags', value: string) {
  const list = filters.value[key]
  const idx = list.indexOf(value)
  if (idx >= 0) list.splice(idx, 1)
  else list.push(value)
}

function statusDot(status: string) {
  return STATUS_COLORS[status] ?? 'bg-slate-500'
}

function closeMobileActions() {
  mobileActionsOpen.value = false
}

const anyBulkBusy = computed(
  () =>
    gaiaFetch.busy ||
    tessFetch.busy ||
    vizierPhotometryFetch.busy ||
    simbadAliasesFetch.busy ||
    astraExport.state.busy,
)

function carryTo(path: string) {
  saveCarryOver(selectedIds.value)
  router.push(`/w/${projectSlug.value}/observations/${path}/`)
}

async function deleteSelected() {
  if (!(await confirmAction({
    title: 'Delete systems',
    message: 'Are you sure you want to delete these systems? This cannot be undone!',
  }))) return
  listActionError.value = ''
  try {
    for (const pk of selectedIds.value) {
      await api(`/api/systems/stars/${pk}/`, { method: 'DELETE' })
    }
    clearSelection()
    await query.refetch()
  } catch (e) {
    listActionError.value = formatApiError(e)
  }
}

async function openGaiaDialog() {
  if (!projectStore.currentProject || gaiaFetch.busy) return
  if (selectedIds.value.length) {
    gaiaDialogMode.value = 'selected'
    projectStarCount.value = null
  } else {
    gaiaDialogMode.value = 'all'
    projectStarCount.value = null
    try {
      const res = await api<PaginatedResponse<unknown>>(
        `/api/systems/stars/?project=${projectStore.currentProject.pk}&page_size=1`,
      )
      projectStarCount.value = res.count
    } catch {
      projectStarCount.value = null
    }
  }
  gaiaDialog.value = true
}

function openAstraExportDialog() {
  if (!projectStore.currentProject || !selectedIds.value.length || astraExport.state.busy) return
  astraExportError.value = ''
  astraExportDialog.value = true
}

async function confirmAstraExport() {
  const project = projectStore.currentProject
  if (!project || !selectedIds.value.length) return
  astraExportDialog.value = false
  astraExportError.value = ''
  try {
    await astraExport.exportStars(selectedIds.value, project.pk)
  } catch (e) {
    astraExportError.value = formatApiError(e)
  }
}

async function confirmGaiaFetch() {
  const project = projectStore.currentProject
  if (!project) return
  gaiaDialog.value = false
  gaiaSummaryMessage.value = ''
  try {
    if (gaiaDialogMode.value === 'all') {
      await gaiaFetch.startBulk([], project.pk, { all: true })
    } else {
      await gaiaFetch.startBulk(selectedIds.value, project.pk)
    }
    const s = gaiaFetch.lastSummary
    if (s) {
      gaiaSummaryMessage.value = `Gaia DR4 fetch complete: ${s.ok} updated, ${s.no_match} no match, ${s.partial} partial, ${s.failed} failed.`
    }
    await query.refetch()
  } catch (e) {
    gaiaSummaryMessage.value = formatApiError(e)
  }
}

async function openTessDialog() {
  if (!projectStore.currentProject || tessFetch.busy) return
  if (selectedIds.value.length) {
    tessDialogMode.value = 'selected'
    projectStarCount.value = null
  } else {
    tessDialogMode.value = 'all'
    projectStarCount.value = null
    try {
      const res = await api<PaginatedResponse<unknown>>(
        `/api/systems/stars/?project=${projectStore.currentProject.pk}&page_size=1`,
      )
      projectStarCount.value = res.count
    } catch {
      projectStarCount.value = null
    }
  }
  tessDialog.value = true
}

async function confirmTessFetch() {
  const project = projectStore.currentProject
  if (!project) return
  tessDialog.value = false
  tessSummaryMessage.value = ''
  try {
    if (tessDialogMode.value === 'all') {
      await tessFetch.startBulk([], project.pk, { all: true })
    } else {
      await tessFetch.startBulk(selectedIds.value, project.pk)
    }
    const s = tessFetch.lastSummary
    if (s) {
      tessSummaryMessage.value =
        `TESS fetch complete: ${s.imported_lightcurves} light curve(s) imported, ` +
        `${s.ok} system(s) updated, ${s.no_match} no match, ${s.partial} partial, ` +
        `${s.skipped_duplicates} duplicate(s) skipped, ${s.failed} failed.`
    }
    await query.refetch()
  } catch (e) {
    tessSummaryMessage.value = formatApiError(e)
  }
}

async function openSimbadDialog() {
  if (!projectStore.currentProject || simbadAliasesFetch.busy) return
  if (selectedIds.value.length) {
    simbadDialogMode.value = 'selected'
    projectStarCount.value = null
  } else {
    simbadDialogMode.value = 'all'
    projectStarCount.value = null
    try {
      const res = await api<PaginatedResponse<unknown>>(
        `/api/systems/stars/?project=${projectStore.currentProject.pk}&page_size=1`,
      )
      projectStarCount.value = res.count
    } catch {
      projectStarCount.value = null
    }
  }
  simbadDialog.value = true
}

async function confirmSimbadFetch() {
  const project = projectStore.currentProject
  if (!project) return
  simbadDialog.value = false
  simbadSummaryMessage.value = ''
  try {
    if (simbadDialogMode.value === 'all') {
      await simbadAliasesFetch.startBulk([], project.pk, { all: true })
    } else {
      await simbadAliasesFetch.startBulk(selectedIds.value, project.pk)
    }
    const s = simbadAliasesFetch.lastSummary
    if (s) {
      simbadSummaryMessage.value =
        `Simbad alias sync complete: ${s.ok} updated, ${s.no_match} not found, ${s.failed} failed` +
        ` (${s.added_total} aliases added).`
    }
    await query.refetch()
  } catch (e) {
    simbadSummaryMessage.value =
      e instanceof Error ? e.message : 'Simbad alias sync failed'
  }
}

async function openVizierDialog() {
  if (!projectStore.currentProject || vizierPhotometryFetch.busy) return
  if (selectedIds.value.length) {
    vizierDialogMode.value = 'selected'
    projectStarCount.value = null
  } else {
    vizierDialogMode.value = 'all'
    projectStarCount.value = null
    try {
      const res = await api<PaginatedResponse<unknown>>(
        `/api/systems/stars/?project=${projectStore.currentProject.pk}&page_size=1`,
      )
      projectStarCount.value = res.count
    } catch {
      projectStarCount.value = null
    }
  }
  vizierDialog.value = true
}

async function confirmVizierFetch() {
  const project = projectStore.currentProject
  if (!project) return
  vizierDialog.value = false
  vizierSummaryMessage.value = ''
  try {
    if (vizierDialogMode.value === 'all') {
      await vizierPhotometryFetch.startBulk([], project.pk, { all: true })
    } else {
      await vizierPhotometryFetch.startBulk(selectedIds.value, project.pk)
    }
    const s = vizierPhotometryFetch.lastSummary
    if (s) {
      vizierSummaryMessage.value =
        `VizieR photometry fetch complete: ${s.bands_updated_total} band(s) updated across ` +
        `${s.ok} system(s), ${s.no_match} no match, ${s.failed} failed.`
    }
    await query.refetch()
  } catch (e) {
    vizierSummaryMessage.value =
      e instanceof Error ? e.message : 'VizieR photometry fetch failed'
  }
}

function openTagDialog() {
  selectedTagIds.value = []
  tagError.value = ''
  tagDialog.value = true
}

async function saveTags() {
  tagError.value = ''
  try {
    for (const pk of selectedIds.value) {
      await api(`/api/systems/stars/${pk}/`, {
        method: 'PATCH',
        body: { tag_ids: selectedTagIds.value },
      })
    }
    tagDialog.value = false
    clearSelection()
    await query.refetch()
  } catch (e) {
    tagError.value = e instanceof Error ? e.message : 'Update failed'
  }
}

function openStatusDialog() {
  newStatus.value = ''
  statusError.value = ''
  statusDialog.value = true
}

async function saveStatus() {
  if (!newStatus.value) {
    statusError.value = 'You need to select a status option!'
    return
  }
  statusError.value = ''
  try {
    for (const pk of selectedIds.value) {
      await api(`/api/systems/stars/${pk}/`, {
        method: 'PATCH',
        body: { observing_status: newStatus.value },
      })
    }
    statusDialog.value = false
    clearSelection()
    await query.refetch()
  } catch (e) {
    statusError.value = e instanceof Error ? e.message : 'Update failed'
  }
}

function openAddDialog() {
  addForm.value = {
    name: '',
    ra: '',
    dec: '',
    classification: '',
    classification_type: 'PH',
    get_simbad: false,
    tag_ids: [],
  }
  csvFile.value = null
  addError.value = ''
  addErrorKind.value = 'error'
  resetSimbadResolveState()
  addDialog.value = true
}

function toggleAddTag(pk: number) {
  const idx = addForm.value.tag_ids.indexOf(pk)
  if (idx >= 0) addForm.value.tag_ids.splice(idx, 1)
  else addForm.value.tag_ids.push(pk)
}

async function uploadCsv() {
  if (!csvFile.value?.length || !projectStore.currentProject) return
  addBusy.value = true
  addError.value = ''
  addErrorKind.value = 'error'
  const fd = new FormData()
  fd.append('project', String(projectStore.currentProject.pk))
  fd.append('gaia_release', csvGaiaRelease.value)
  for (const f of csvFile.value) fd.append('system', f)
  try {
    const res = await api<string>('/api/systems/stars/bulk-upload/', { method: 'POST', body: fd })
    addError.value = typeof res === 'string' ? res : 'Upload complete.'
    addErrorKind.value = 'success'
    await query.refetch()
  } catch (e) {
    addError.value = e instanceof Error ? e.message : String(e)
    addErrorKind.value = 'error'
  } finally {
    addBusy.value = false
  }
}

async function addSystem() {
  if (!projectStore.currentProject) return
  addBusy.value = true
  addError.value = ''
  addErrorKind.value = 'error'
  try {
    await api('/api/systems/stars/create-from-form/', {
      method: 'POST',
      body: {
        project: projectStore.currentProject.pk,
        name: addForm.value.name,
        ra: addForm.value.ra,
        dec: addForm.value.dec,
        classification: addForm.value.classification,
        classification_type: addForm.value.classification_type,
        get_simbad: addForm.value.get_simbad,
        tag_ids: addForm.value.tag_ids,
      },
    })
    addDialog.value = false
    await query.refetch()
  } catch (e) {
    addError.value = e instanceof Error ? e.message : String(e)
  } finally {
    addBusy.value = false
  }
}
</script>

<template>
  <div class="space-y-4">
    <SystemsSectionNav />

    <AppAlert v-if="listActionError" kind="error">{{ listActionError }}</AppAlert>
    <AppAlert v-if="gaiaSummaryMessage" kind="info">{{ gaiaSummaryMessage }}</AppAlert>
    <AppAlert v-if="tessSummaryMessage" kind="info">{{ tessSummaryMessage }}</AppAlert>
    <AppAlert v-if="simbadSummaryMessage" kind="info">{{ simbadSummaryMessage }}</AppAlert>
    <AppAlert v-if="vizierSummaryMessage" kind="info">{{ vizierSummaryMessage }}</AppAlert>

    <DataTablePage
      hide-title
    :columns="[
      { id: 'name', header: 'Name' },
      { id: 'ra_hms', header: 'RA' },
      { id: 'dec_dms', header: 'Dec' },
      { id: 'classification', header: 'Type' },
      { id: 'nphot', header: 'Phot' },
      { id: 'nspec', header: 'Spec' },
      { id: 'nlc', header: 'LC' },
      { id: 'analyses', header: 'Analyses' },
      { id: 'tags', header: 'Tags' },
      { id: 'observing_status', header: 'Status' },
    ]"
    :rows="rows"
    :count="query.data.value?.count ?? 0"
    :page="page"
    :page-size="pageSize"
      :loading="query.isLoading.value"
      :empty-message="emptyMessage"
      :selected="selected"
      :selectable="canAdd"
      @update:page="page = $event"
    @update:page-size="pageSize = $event"
    @toggle-row="toggleRow"
    @toggle-all="toggleAll(rows)"
  >
    <template #actions>
      <div class="flex w-full basis-full items-center gap-2 md:hidden">
        <AppButton
          v-if="canAdd"
          variant="primary"
          class="inline-flex shrink-0 items-center gap-1.5"
          @click="openAddDialog"
        >
          <Plus class="w-4 h-4" />
          Add system(s)
        </AppButton>
        <RouterLink
          v-if="canAdd"
          :to="`/w/${projectSlug}/interop/import/`"
          class="aots-btn-secondary inline-flex shrink-0 items-center gap-1.5 text-sm"
        >
          ASTRA import
        </RouterLink>
        <AppButton
          v-if="canAdd"
          variant="secondary"
          class="inline-flex shrink-0 items-center gap-1.5"
          :disabled="!selectedIds.length || astraExport.state.busy"
          @click="openAstraExportDialog"
        >
          ASTRA export
        </AppButton>
        <div class="relative ml-auto">
          <button
            type="button"
            class="aots-btn-icon !p-2"
            aria-label="Table actions"
            :aria-expanded="mobileActionsOpen"
            @click="mobileActionsOpen = !mobileActionsOpen"
          >
            <Menu class="h-5 w-5" />
          </button>
          <button
            v-if="mobileActionsOpen"
            type="button"
            class="fixed inset-0 z-10 cursor-default"
            aria-label="Close actions menu"
            @click="closeMobileActions"
          />
          <div
            v-if="mobileActionsOpen"
            class="aots-panel absolute right-0 top-full z-20 mt-1 flex min-w-[14rem] flex-col gap-0.5 p-1 shadow-lg"
          >
            <AppButton
              variant="ghost"
              size="sm"
              class="w-full justify-start"
              @click="closeMobileActions(); filterOpen = true"
            >
              Filters
            </AppButton>
            <template v-if="canAdd">
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="!selectedIds.length"
                @click="closeMobileActions(); openTagDialog()"
              >
                Edit tags
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="!selectedIds.length"
                @click="closeMobileActions(); openStatusDialog()"
              >
                Change status
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="gaiaFetch.busy"
                @click="closeMobileActions(); openGaiaDialog()"
              >
                Fetch Gaia
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="tessFetch.busy"
                @click="closeMobileActions(); openTessDialog()"
              >
                Fetch TESS
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="vizierPhotometryFetch.busy"
                @click="closeMobileActions(); openVizierDialog()"
              >
                Fetch Photometry
              </AppButton>
              <AppButton
                v-if="auth.canSyncSimbadAliases"
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="simbadAliasesFetch.busy"
                @click="closeMobileActions(); openSimbadDialog()"
              >
                Update aliases
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="!selectedIds.length"
                @click="closeMobileActions(); carryTo('spectra')"
              >
                Carry-over → Spectra
              </AppButton>
              <AppButton
                variant="ghost"
                size="sm"
                class="w-full justify-start"
                :disabled="!selectedIds.length"
                @click="closeMobileActions(); carryTo('lightcurves')"
              >
                Carry-over → LC
              </AppButton>
              <AppButton
                variant="danger"
                size="sm"
                class="w-full justify-start"
                :disabled="!selectedIds.length"
                @click="closeMobileActions(); deleteSelected()"
              >
                Delete
              </AppButton>
            </template>
          </div>
        </div>
      </div>

      <div
        v-if="anyBulkBusy"
        class="flex w-full basis-full flex-col gap-1 md:hidden"
      >
        <BulkDownloadProgress :status="gaiaFetch.status" :busy="gaiaFetch.busy" />
        <BulkDownloadProgress :status="tessFetch.status" :busy="tessFetch.busy" />
        <BulkDownloadProgress :status="vizierPhotometryFetch.status" :busy="vizierPhotometryFetch.busy" />
        <BulkDownloadProgress
          v-if="auth.canSyncSimbadAliases"
          :status="simbadAliasesFetch.status"
          :busy="simbadAliasesFetch.busy"
        />
        <BulkDownloadProgress :status="astraExport.state.status" :busy="astraExport.state.busy" />
      </div>

      <div class="hidden md:contents">
      <AppButton variant="secondary" @click="filterOpen = true">Filters</AppButton>
      <AppButton
        v-if="canAdd"
        variant="primary"
        class="inline-flex items-center gap-1.5"
        @click="openAddDialog"
      >
        <Plus class="w-4 h-4" />
        Add system(s)
      </AppButton>
      <template v-if="canAdd">
        <AppButton
          variant="secondary"
          :disabled="!selectedIds.length"
          @click="openTagDialog"
        >
          Edit tags
        </AppButton>
        <AppButton
          variant="secondary"
          :disabled="!selectedIds.length"
          @click="openStatusDialog"
        >
          Change status
        </AppButton>
        <AppButton
          variant="secondary"
          :disabled="gaiaFetch.busy"
          @click="openGaiaDialog"
        >
          Fetch Gaia
        </AppButton>
        <BulkDownloadProgress :status="gaiaFetch.status" :busy="gaiaFetch.busy" />
        <AppButton
          variant="secondary"
          :disabled="tessFetch.busy"
          @click="openTessDialog"
        >
          Fetch TESS
        </AppButton>
        <BulkDownloadProgress :status="tessFetch.status" :busy="tessFetch.busy" />
        <AppButton
          variant="secondary"
          :disabled="vizierPhotometryFetch.busy"
          @click="openVizierDialog"
        >
          Fetch Photometry
        </AppButton>
        <BulkDownloadProgress :status="vizierPhotometryFetch.status" :busy="vizierPhotometryFetch.busy" />
        <template v-if="auth.canSyncSimbadAliases">
          <AppButton
            variant="secondary"
            :disabled="simbadAliasesFetch.busy"
            @click="openSimbadDialog"
          >
            Update aliases
          </AppButton>
          <BulkDownloadProgress :status="simbadAliasesFetch.status" :busy="simbadAliasesFetch.busy" />
        </template>
        <RouterLink
          v-if="canAdd"
          :to="`/w/${projectSlug}/interop/import/`"
          class="aots-btn-secondary inline-flex items-center gap-1.5"
        >
          ASTRA import
        </RouterLink>
        <AppButton
          v-if="canAdd"
          variant="secondary"
          :disabled="!selectedIds.length || astraExport.state.busy"
          @click="openAstraExportDialog"
        >
          ASTRA export
        </AppButton>
        <BulkDownloadProgress :status="astraExport.state.status" :busy="astraExport.state.busy" />
        <AppButton
          variant="secondary"
          :disabled="!selectedIds.length"
          @click="carryTo('spectra')"
        >
          Carry-over → Spectra
        </AppButton>
        <AppButton
          variant="secondary"
          :disabled="!selectedIds.length"
          @click="carryTo('lightcurves')"
        >
          Carry-over → LC
        </AppButton>
        <AppButton
          variant="danger"
          :disabled="!selectedIds.length"
          @click="deleteSelected"
        >
          Delete
        </AppButton>
      </template>
      </div>
    </template>

    <template #cell-name="{ row }">
      <div>
        <RouterLink :to="`/w/${projectSlug}/systems/stars/${row.pk}`">{{ row.name }}</RouterLink>
        <span
          v-if="nameMatchHint(row)"
          class="block text-[10px] leading-tight text-aots-muted"
        >
          {{ nameMatchHint(row) }}
        </span>
      </div>
    </template>

    <template #cell-classification="{ row }">
      <span
        :class="`classification-${row.classification_type}`"
        :title="row.classification_type_display"
      >
        {{ row.classification || '—' }}
      </span>
    </template>

    <template #cell-analyses="{ row }">
      <span v-if="!row.analyses?.length" class="text-aots-faint-extra">—</span>
      <RouterLink
        v-for="(item, index) in row.analyses"
        :key="`${row.pk}-${index}-${item.href}`"
        :to="item.href"
        class="aots-analysis-badge"
        :style="{ backgroundColor: item.color }"
        :title="item.name"
      >
        {{ analysisInitial(item.name) }}
      </RouterLink>
    </template>

    <template #cell-tags="{ row }">
      <span v-if="!row.tags?.length" class="text-aots-faint-extra">—</span>
      <span
        v-for="tag in row.tags"
        :key="tag.pk"
        class="aots-tag-chip"
        :style="{ borderColor: tag.color }"
        :title="tag.description"
      >
        {{ tag.name }}
      </span>
    </template>

    <template #cell-observing_status="{ row }">
      <span
        class="inline-flex items-center gap-1.5"
        :title="row.observing_status_display"
      >
        <i
          class="inline-block w-2 h-2 rounded-full shrink-0"
          :class="statusDot(row.observing_status)"
        />
        <span class="text-xs text-aots-muted">{{ row.observing_status_display }}</span>
      </span>
    </template>
  </DataTablePage>

  <ListFilterPanel
    :open="filterOpen"
    @close="filterOpen = false"
    @clear="clearFilters(); query.refetch()"
    @apply="filterOpen = false; query.refetch()"
  >
    <input v-model="filters.name" placeholder="Name or alias" class="aots-field" />
    <input
      v-model="filters.coordinates"
      placeholder="Coordinates (ra -- dec)"
      class="aots-field"
      title="00:00:00 +00:00:00 or 000.000 +00.000"
    />
    <input v-model="filters.ra" placeholder="RA min -- max" class="aots-field" />
    <input v-model="filters.dec" placeholder="Dec min -- max" class="aots-field" />
    <input v-model="filters.classification" placeholder="Type / class string" class="aots-field" />
    <div class="grid grid-cols-2 gap-2">
      <input v-model="filters.mag_min" placeholder="G-mag min" class="aots-field-sm" />
      <input v-model="filters.mag_max" placeholder="G-mag max" class="aots-field-sm" />
    </div>
    <div class="grid grid-cols-2 gap-2">
      <input v-model="filters.nphot_min" placeholder="#phot min" class="aots-field-sm" />
      <input v-model="filters.nphot_max" placeholder="#phot max" class="aots-field-sm" />
    </div>
    <div class="grid grid-cols-2 gap-2">
      <input v-model="filters.nspec_min" placeholder="#spec min" class="aots-field-sm" />
      <input v-model="filters.nspec_max" placeholder="#spec max" class="aots-field-sm" />
    </div>
    <div class="grid grid-cols-2 gap-2">
      <input v-model="filters.nlc_min" placeholder="#lc min" class="aots-field-sm" />
      <input v-model="filters.nlc_max" placeholder="#lc max" class="aots-field-sm" />
    </div>

    <div class="space-y-1">
      <p class="text-xs text-aots-muted">Type</p>
      <label
        v-for="opt in TYPE_OPTIONS"
        :key="opt.value"
        class="flex items-center gap-2 text-sm"
      >
        <input
          type="checkbox"
          :checked="filters.classification_type.includes(opt.value)"
          @change="toggleFilterArray('classification_type', opt.value)"
        />
        {{ opt.label }}
      </label>
    </div>

    <div class="space-y-1">
      <p class="text-xs text-aots-muted">Status</p>
      <label
        v-for="opt in STATUS_OPTIONS"
        :key="opt.value"
        class="flex items-center gap-2 text-sm"
      >
        <input
          type="checkbox"
          :checked="filters.status.includes(opt.value)"
          @change="toggleFilterArray('status', opt.value)"
        />
        {{ opt.label }}
      </label>
    </div>

    <div v-if="allTags?.results?.length" class="space-y-1">
      <p class="text-xs text-aots-muted">Tags</p>
      <label
        v-for="tag in allTags.results"
        :key="tag.pk"
        class="flex items-center gap-2 text-sm"
      >
        <input
          type="checkbox"
          :checked="filters.tags.includes(String(tag.pk))"
          @change="toggleFilterArray('tags', String(tag.pk))"
        />
        {{ tag.name }}
      </label>
    </div>
  </ListFilterPanel>

  <dialog
    v-if="tagDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="tagDialog = false"
  >
    <div class="aots-panel w-full max-w-sm">
      <h3 class="font-medium mb-3">Add/remove tags</h3>
      <ul class="space-y-1 text-sm max-h-60 overflow-y-auto">
        <li v-for="tag in allTags?.results ?? []" :key="tag.pk">
          <label class="flex items-center gap-2">
            <input v-model="selectedTagIds" type="checkbox" :value="tag.pk" />
            {{ tag.name }}
          </label>
        </li>
      </ul>
      <AppAlert v-if="tagError" kind="error" class="mt-2">{{ tagError }}</AppAlert>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="saveTags">Update</AppButton>
        <AppButton variant="ghost" @click="tagDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="astraExportDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="astraExportDialog = false"
  >
    <div class="aots-panel w-full max-w-md">
      <h3 class="font-medium mb-3">Export ASTRA package</h3>
      <p class="text-sm text-aots-muted">
        Export {{ selectedIds.length }} selected system(s) as a <code>.astra</code> file
        compatible with ASTRA.
      </p>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="confirmAstraExport">Export</AppButton>
        <AppButton variant="ghost" @click="astraExportDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <AppAlert v-if="astraExportError" kind="error" class="mt-2">{{ astraExportError }}</AppAlert>

  <dialog
    v-if="gaiaDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="gaiaDialog = false"
  >
    <div class="aots-panel w-full max-w-md">
      <h3 class="font-medium mb-3">Fetch Gaia DR4</h3>
      <p v-if="gaiaDialogMode === 'selected'" class="text-sm text-aots-muted">
        Fetch Gaia DR4 data for {{ selectedIds.length }} selected system(s)?
        Existing Gaia DR4 measurements will be replaced.
      </p>
      <template v-else>
        <AppAlert kind="warning" class="mb-3">
          You are about to fetch Gaia DR4 for
          <template v-if="projectStarCount != null">{{ projectStarCount }}</template>
          <template v-else>all</template>
          systems in this project.
        </AppAlert>
        <p class="text-sm text-aots-muted">
          Existing Gaia DR4 measurements will be replaced. This may take a while.
        </p>
      </template>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="confirmGaiaFetch">Fetch Gaia DR4</AppButton>
        <AppButton variant="ghost" @click="gaiaDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="tessDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="tessDialog = false"
  >
    <div class="aots-panel w-full max-w-md">
      <h3 class="font-medium mb-3">Fetch TESS</h3>
      <p v-if="tessDialogMode === 'selected'" class="text-sm text-aots-muted">
        Fetch TESS light curves for {{ selectedIds.length }} selected system(s)?
        Existing sector light curves are skipped as duplicates.
      </p>
      <template v-else>
        <AppAlert kind="warning" class="mb-3">
          You are about to fetch TESS light curves for
          <template v-if="projectStarCount != null">{{ projectStarCount }}</template>
          <template v-else>all</template>
          systems in this project.
        </AppAlert>
        <p class="text-sm text-aots-muted">
          Downloads can take a while depending on the number of systems and TESS sectors.
        </p>
      </template>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="confirmTessFetch">Fetch TESS</AppButton>
        <AppButton variant="ghost" @click="tessDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="simbadDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="simbadDialog = false"
  >
    <div class="aots-panel w-full max-w-md">
      <h3 class="font-medium mb-3">Update aliases from Simbad</h3>
      <p v-if="simbadDialogMode === 'selected'" class="text-sm text-aots-muted">
        Fetch alternative names from Simbad for {{ selectedIds.length }} selected system(s)?
        Existing aliases are kept; only new names are added.
      </p>
      <template v-else>
        <AppAlert kind="warning" class="mb-3">
          You are about to update Simbad aliases for
          <template v-if="projectStarCount != null">{{ projectStarCount }}</template>
          <template v-else>all</template>
          systems in this project.
        </AppAlert>
        <p class="text-sm text-aots-muted">
          Existing aliases are kept; only new names are added. This may take a while.
        </p>
      </template>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="confirmSimbadFetch">Update from Simbad</AppButton>
        <AppButton variant="ghost" @click="simbadDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="vizierDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="vizierDialog = false"
  >
    <div class="aots-panel w-full max-w-md">
      <h3 class="font-medium mb-3">Fetch photometry from VizieR</h3>
      <p v-if="vizierDialogMode === 'selected'" class="text-sm text-aots-muted">
        Fetch photometry from VizieR for {{ selectedIds.length }} selected system(s)?
        Existing values for matching bands will be replaced.
      </p>
      <template v-else>
        <AppAlert kind="warning" class="mb-3">
          You are about to fetch VizieR photometry for
          <template v-if="projectStarCount != null">{{ projectStarCount }}</template>
          <template v-else>all</template>
          systems in this project.
        </AppAlert>
        <p class="text-sm text-aots-muted">
          Existing values for matching bands will be replaced. This may take a while.
        </p>
      </template>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="confirmVizierFetch">Fetch from VizieR</AppButton>
        <AppButton variant="ghost" @click="vizierDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="statusDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="statusDialog = false"
  >
    <div class="aots-panel w-full max-w-xs">
      <h3 class="font-medium mb-3">Change status</h3>
      <ul class="space-y-2 text-sm">
        <li v-for="opt in STATUS_OPTIONS" :key="opt.value">
          <label class="flex items-center gap-2">
            <input v-model="newStatus" type="radio" :value="opt.value" />
            {{ opt.label }}
          </label>
        </li>
      </ul>
      <AppAlert v-if="statusError" kind="error" class="mt-2">{{ statusError }}</AppAlert>
      <div class="flex gap-2 mt-4">
        <AppButton variant="primary" @click="saveStatus">Update</AppButton>
        <AppButton variant="ghost" @click="statusDialog = false">Cancel</AppButton>
      </div>
    </div>
  </dialog>

  <dialog
    v-if="addDialog"
    open
    class="fixed inset-0 z-50 m-0 flex items-center justify-center bg-aots-overlay p-4 w-full max-w-none h-full max-h-none"
    @click.self="addDialog = false"
  >
    <div class="aots-panel w-full max-w-2xl max-h-[90vh] overflow-y-auto space-y-6">
      <div class="flex items-center justify-between gap-4">
        <h3 class="font-medium">Add system(s)</h3>
        <AppButton variant="ghost" class="shrink-0" @click="addDialog = false">Close</AppButton>
      </div>

      <section class="space-y-3">
        <h4 class="text-sm font-medium text-aots-muted">Bulk upload (.csv)</h4>
        <input type="file" accept=".csv" class="aots-field w-full" @change="(e) => csvFile = (e.target as HTMLInputElement).files" />
        <label class="block">
          <span class="aots-label">Gaia release of the Gaia columns (parallax, proper motion, phot_*_mean_mag)</span>
          <select v-model="csvGaiaRelease" class="aots-select w-full sm:w-auto">
            <option value="DR4">Gaia DR4</option>
            <option value="DR3">Gaia DR3</option>
          </select>
          <span class="block text-xs text-aots-muted mt-1">A <code>gaia_release</code> column (DR3 / DR4) overrides this per row.</span>
        </label>
        <div class="flex flex-wrap items-center gap-x-6 gap-y-2">
          <AppButton
            variant="secondary"
            :disabled="addBusy || !csvFile?.length"
            @click="uploadCsv"
          >
            Upload .csv file
          </AppButton>
          <AppButton
            variant="link"
            size="sm"
            href="/media/docs/Bulk_system_example.csv"
            target="_blank"
            rel="noopener"
          >
            Example .csv file
          </AppButton>
        </div>
      </section>

      <section class="space-y-3 border-t border-aots pt-4">
        <h4 class="text-sm font-medium text-aots-muted">Single system</h4>
        <label class="flex items-center gap-2">
          <input v-model="addForm.get_simbad" type="checkbox" />
          <span>Use Simbad (coordinates and spectral classification are filled automatically)</span>
        </label>
        <div class="grid sm:grid-cols-2 gap-3">
          <label class="block sm:col-span-2">
            <span class="aots-label">Name (main id) *</span>
            <div class="flex gap-2">
              <input
                v-model="addForm.name"
                type="text"
                class="aots-field w-full"
                @blur="addForm.get_simbad && resolveSimbadName()"
              />
              <AppButton
                v-if="addForm.get_simbad"
                variant="secondary"
                class="shrink-0"
                :disabled="simbadResolving || !addForm.name.trim()"
                @click="resolveSimbadName"
              >
                {{ simbadResolving ? 'Resolving…' : 'Resolve' }}
              </AppButton>
            </div>
          </label>
          <AppAlert
            v-if="addForm.get_simbad && (simbadMessage || simbadResolving)"
            :kind="simbadAmbiguous.length ? 'warning' : 'info'"
            class="sm:col-span-2"
          >
            <template v-if="simbadResolving">Looking up name in Simbad…</template>
            <template v-else>{{ simbadMessage }}</template>
          </AppAlert>
          <ul
            v-if="addForm.get_simbad && simbadAmbiguous.length"
            class="sm:col-span-2 space-y-1 max-h-40 overflow-y-auto rounded border border-aots p-2 text-sm"
          >
            <li v-for="match in simbadAmbiguous" :key="match.main_id">
              <button
                type="button"
                class="w-full text-left rounded px-2 py-1 hover:bg-aots-surface-muted/60"
                @click="selectSimbadMatch(match)"
              >
                <span class="font-medium">{{ match.main_id }}</span>
                <span class="text-aots-muted ml-2">{{ match.ra }}, {{ match.dec }}</span>
                <span v-if="match.classification" class="text-aots-muted ml-2">{{ match.classification }}</span>
              </button>
            </li>
          </ul>
          <label class="block">
            <span class="aots-label">Right ascension{{ addForm.get_simbad ? '' : ' *' }}</span>
            <input
              v-model="addForm.ra"
              type="text"
              class="aots-field w-full"
              :readonly="addForm.get_simbad"
            />
          </label>
          <label class="block">
            <span class="aots-label">Declination{{ addForm.get_simbad ? '' : ' *' }}</span>
            <input
              v-model="addForm.dec"
              type="text"
              class="aots-field w-full"
              :readonly="addForm.get_simbad"
            />
          </label>
          <label class="block">
            <span class="aots-label">Spectral classification</span>
            <input
              v-model="addForm.classification"
              type="text"
              class="aots-field w-full"
              :readonly="addForm.get_simbad"
            />
          </label>
          <label class="block">
            <span class="aots-label">Classification type</span>
            <select v-model="addForm.classification_type" class="aots-select w-full" :disabled="addForm.get_simbad">
              <option value="PH">Photometric</option>
              <option value="SP">Spectroscopic</option>
            </select>
          </label>
        </div>
        <div v-if="allTags?.results?.length" class="space-y-1">
          <p class="aots-label">Tags</p>
          <label
            v-for="tag in allTags.results"
            :key="tag.pk"
            class="flex items-center gap-2 text-sm"
          >
            <input
              type="checkbox"
              :checked="addForm.tag_ids.includes(tag.pk)"
              @change="toggleAddTag(tag.pk)"
            />
            {{ tag.name }}
          </label>
        </div>
        <AppButton
          variant="primary"
          :disabled="addBusy || !addForm.name || (addForm.get_simbad && simbadAmbiguous.length > 0)"
          @click="addSystem"
        >
          Add system
        </AppButton>
      </section>

      <AppAlert v-if="addError" :kind="addErrorKind" class="whitespace-pre-wrap">{{ addError }}</AppAlert>
    </div>
  </dialog>
  </div>
</template>
