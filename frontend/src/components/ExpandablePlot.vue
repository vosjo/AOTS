<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Maximize2, X } from '@lucide/vue'
import AppButton from '@/components/AppButton.vue'
import BokehPlot from '@/components/BokehPlot.vue'
import type { BokehEmbedItem } from '@/types/bokeh'

const props = withDefaults(
  defineProps<{
    item: BokehEmbedItem
    title?: string
    compact?: boolean
  }>(),
  { title: 'Plot', compact: false },
)

const open = ref(false)

// Bokeh renders into the element with item.target_id; the enlarged copy needs
// its own id or it would replace the inline plot.
const largeItem = computed<BokehEmbedItem>(() => ({
  ...props.item,
  target_id: `${props.item.target_id}-expanded`,
}))

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') open.value = false
}

watch(open, (isOpen) => {
  if (isOpen) window.addEventListener('keydown', onKeydown)
  else window.removeEventListener('keydown', onKeydown)
})

onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="space-y-1">
    <div class="flex flex-wrap items-center justify-end gap-2">
      <slot name="controls" />
      <AppButton
        variant="icon"
        size="sm"
        class="!p-1.5"
        :title="`Enlarge ${title.toLowerCase()}`"
        @click="open = true"
      >
        <Maximize2 class="h-4 w-4" />
      </AppButton>
    </div>
    <BokehPlot
      :compact="compact"
      :item="item"
    />

    <Teleport to="body">
      <div
        v-if="open"
        class="fixed inset-0 z-[60] flex items-center justify-center bg-aots-overlay p-4"
        role="dialog"
        aria-modal="true"
        :aria-label="title"
        @click.self="open = false"
      >
        <div class="aots-panel expanded-panel flex flex-col gap-2 shadow-lg">
          <div class="flex items-center justify-between gap-2">
            <h2 class="text-sm font-medium text-aots-strong">
              {{ title }}
            </h2>
            <div class="flex items-center gap-2">
              <slot name="controls" />
              <AppButton
                variant="icon"
                size="sm"
                class="!p-1.5"
                title="Close"
                @click="open = false"
              >
                <X class="h-4 w-4" />
              </AppButton>
            </div>
          </div>
          <BokehPlot
            compact
            :item="largeItem"
          />
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* Plots keep their aspect ratio (scale_width), so cap the width by height too. */
.expanded-panel {
  width: min(96vw, calc((100vh - 7rem) * 1.6));
  max-height: calc(100vh - 2rem);
  overflow: auto;
}
</style>
