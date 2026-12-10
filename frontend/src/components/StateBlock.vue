<script setup lang="ts">
// Loading, error and empty states for one data source. Renders the default
// slot only when there is data to show. Each state keeps the frame it sits in.
// Pass a useAsync result as `source`, or loading/error and handle `retry`.
import { computed } from 'vue'
import type { AsyncState } from '../lib/useAsync'
import AppIcon, { type IconName } from './AppIcon.vue'
import UiNotice from './UiNotice.vue'

const props = withDefaults(
  defineProps<{
    source?: AsyncState<unknown>
    loading?: boolean
    error?: string | null
    empty?: boolean
    emptyIcon?: IconName
    emptyTitle?: string
    emptyText?: string
    /** Skeleton rows while loading. */
    rows?: number
  }>(),
  { rows: 3, emptyIcon: 'inbox' },
)
const emit = defineEmits<{ retry: [] }>()

const busy = computed(() => {
  const s = props.source
  return s ? s.loading.value && !s.data.value : props.loading
})
const failure = computed(() => (props.source ? props.source.error.value : props.error))
function retry(): void {
  if (props.source) void props.source.reload()
  else emit('retry')
}
</script>

<template>
  <div v-if="failure" class="p-3">
    <UiNotice tone="danger" class="mb-0" role="alert">
      <span class="notice-title">Could not load this</span>
      {{ failure }}
      <template #action>
        <button type="button" class="btn btn-sm btn-secondary" @click="retry">Try again</button>
      </template>
    </UiNotice>
  </div>
  <div v-else-if="busy" class="skeleton" aria-busy="true" aria-live="polite">
    <span class="visually-hidden">Loading</span>
    <span v-for="n in rows * 2" :key="n" class="skeleton-line" aria-hidden="true"></span>
  </div>
  <div v-else-if="empty" class="empty-state">
    <AppIcon :name="emptyIcon" :size="24" class="empty-state-icon" />
    <p class="empty-state-title">{{ emptyTitle ?? 'Nothing here' }}</p>
    <p v-if="emptyText" class="empty-state-text">{{ emptyText }}</p>
    <slot name="empty-action" />
  </div>
  <slot v-else />
</template>
