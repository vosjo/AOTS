<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import { FileArchive, FileUp, Loader2, Upload, X } from '@lucide/vue'
import AppAlert from '@/components/AppAlert.vue'
import AppButton from '@/components/AppButton.vue'
import SystemsSectionNav from '@/components/SystemsSectionNav.vue'
import { api, formatApiError } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import { useProjectPermissions } from '@/composables/useProjectPermissions'

const route = useRoute()
const projectStore = useProjectStore()
const queryClient = useQueryClient()
const { canAdd } = useProjectPermissions()

const SUMMARY_LABELS: Record<string, string> = {
  created_stars: 'Stars created',
  updated_stars: 'Stars updated',
  created_spectra: 'Spectra',
  created_lightcurves: 'Light curves',
  created_analyses: 'Analyses',
}

const projectSlug = computed(() => route.params.projectSlug as string)
const fileInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const dragging = ref(false)
const busy = ref(false)
const message = ref('')
const messageKind = ref<'success' | 'error'>('success')
const resultSummary = ref<Record<string, number> | null>(null)
const warnings = ref<string[]>([])

const fileSize = computed(() => {
  const bytes = selectedFile.value?.size ?? 0
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} kB`
})

async function pollTask(taskId: string) {
  for (let i = 0; i < 120; i++) {
    const status = await api<{ status: string; error?: string }>(`/api/interop/astra/import/${taskId}/`)
    if (status.status === 'SUCCESS' || status.status === 'success') {
      return await api<{
        summary: Record<string, number>
        warnings: string[]
      }>(`/api/interop/astra/import/${taskId}/result/`)
    }
    if (status.status === 'FAILURE' || status.status === 'failure') {
      throw new Error(status.error ? `Import failed: ${status.error}` : 'Import failed.')
    }
    await new Promise((r) => setTimeout(r, 1000))
  }
  throw new Error('Import timed out.')
}

function resetResult() {
  message.value = ''
  resultSummary.value = null
  warnings.value = []
}

function selectFile(file: File | null | undefined) {
  resetResult()
  if (file && !file.name.toLowerCase().endsWith('.astra')) {
    selectedFile.value = null
    messageKind.value = 'error'
    message.value = `“${file.name}” is not an .astra package.`
    return
  }
  selectedFile.value = file ?? null
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  selectFile(input.files?.[0])
  // Allow choosing the same file again after removing it.
  input.value = ''
}

function onDragLeave(event: DragEvent) {
  // dragleave also fires when moving onto a child element.
  const zone = event.currentTarget as HTMLElement
  if (!zone.contains(event.relatedTarget as Node | null)) dragging.value = false
}

function onDrop(event: DragEvent) {
  dragging.value = false
  if (busy.value) return
  selectFile(event.dataTransfer?.files?.[0])
}

function openFilePicker() {
  if (!busy.value) fileInput.value?.click()
}

async function startImport() {
  const project = projectStore.currentProject
  if (!selectedFile.value || !project) return
  busy.value = true
  resetResult()
  try {
    const fd = new FormData()
    fd.append('file', selectedFile.value)
    fd.append('project', String(project.pk))
    const { task_id } = await api<{ task_id: string }>('/api/interop/astra/import/?async=1', {
      method: 'POST',
      body: fd,
    })
    const result = await pollTask(task_id)
    // An import touches systems, observations, analyses and parameters:
    // drop all cached lists so e.g. the systems table shows new stars at once.
    await queryClient.invalidateQueries()
    resultSummary.value = result.summary
    warnings.value = result.warnings ?? []
    messageKind.value = 'success'
    message.value = `${selectedFile.value.name} imported.`
    selectedFile.value = null
  } catch (e) {
    messageKind.value = 'error'
    message.value = formatApiError(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <SystemsSectionNav />

    <section class="aots-panel max-w-xl space-y-4">
      <div class="space-y-1">
        <h2 class="text-lg font-medium">
          Import ASTRA package
        </h2>
        <p class="text-sm text-aots-muted">
          Upload a <code>.astra</code> file exported from ASTRA. Stars, spectra, light curves,
          and analyses are merged into this project.
        </p>
      </div>

      <AppAlert
        v-if="!canAdd"
        kind="info"
      >
        You need write access to import data.
      </AppAlert>

      <template v-else>
        <input
          ref="fileInput"
          type="file"
          accept=".astra"
          class="sr-only"
          tabindex="-1"
          aria-hidden="true"
          @change="onFileChange"
        >

        <div
          v-if="!selectedFile"
          class="astra-dropzone"
          :class="{ 'astra-dropzone--active': dragging }"
          @click="openFilePicker"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="onDragLeave"
          @drop.prevent="onDrop"
        >
          <FileUp
            class="h-8 w-8 text-aots-muted"
            aria-hidden="true"
          />
          <p class="text-sm text-aots-strong">
            Drag an <code>.astra</code> file here
          </p>
          <p class="text-xs text-aots-muted">
            or
          </p>
          <AppButton
            variant="secondary"
            size="sm"
            @click.stop="openFilePicker"
          >
            Choose file…
          </AppButton>
        </div>

        <div
          v-else
          class="astra-file"
        >
          <FileArchive
            class="h-6 w-6 shrink-0 text-aots-muted"
            aria-hidden="true"
          />
          <div class="min-w-0 flex-1">
            <p
              class="truncate text-sm font-medium text-aots-strong"
              :title="selectedFile.name"
            >
              {{ selectedFile.name }}
            </p>
            <p class="text-xs text-aots-muted">
              {{ fileSize }}
            </p>
          </div>
          <AppButton
            variant="icon"
            size="sm"
            class="!p-1.5"
            title="Remove file"
            :disabled="busy"
            @click="selectFile(null)"
          >
            <X class="h-4 w-4" />
          </AppButton>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <AppButton
            variant="primary"
            :disabled="busy || !selectedFile"
            @click="startImport"
          >
            <Loader2
              v-if="busy"
              class="h-4 w-4 animate-spin"
            />
            <Upload
              v-else
              class="h-4 w-4"
            />
            {{ busy ? 'Importing…' : 'Import' }}
          </AppButton>
          <AppButton
            variant="secondary"
            :to="`/w/${projectSlug}/systems/stars/`"
          >
            Back to stars
          </AppButton>
        </div>
      </template>

      <AppAlert
        v-if="message"
        :kind="messageKind"
      >
        <p class="break-words">
          {{ message }}
        </p>
        <dl
          v-if="resultSummary && messageKind === 'success'"
          class="mt-2 grid grid-cols-[auto_auto] justify-start gap-x-4 gap-y-0.5 text-sm"
        >
          <template
            v-for="(count, key) in resultSummary"
            :key="key"
          >
            <dt>{{ SUMMARY_LABELS[key] ?? key }}</dt>
            <dd class="font-medium tabular-nums">
              {{ count }}
            </dd>
          </template>
        </dl>
      </AppAlert>

      <AppAlert
        v-if="warnings.length"
        kind="warning"
        :title="`${warnings.length} item${warnings.length === 1 ? '' : 's'} skipped`"
      >
        <ul class="list-disc space-y-1 pl-4 text-sm">
          <li
            v-for="(warn, idx) in warnings"
            :key="idx"
            class="break-words"
          >
            {{ warn }}
          </li>
        </ul>
      </AppAlert>
    </section>
  </div>
</template>

<style scoped>
.astra-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.375rem;
  padding: 1.75rem 1rem;
  border: 2px dashed var(--aots-border);
  border-radius: 0.5rem;
  background-color: var(--aots-surface-muted);
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.astra-dropzone:hover,
.astra-dropzone--active {
  border-color: var(--aots-accent);
}

.astra-dropzone--active {
  box-shadow: 0 0 0 3px var(--aots-focus-ring);
}

.astra-file {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.75rem;
  border: 1px solid var(--aots-border);
  border-radius: 0.5rem;
  background-color: var(--aots-surface-input);
}
</style>
