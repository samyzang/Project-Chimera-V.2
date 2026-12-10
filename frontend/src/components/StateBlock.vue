<script setup lang="ts">
// Loading, error and empty states for one data source. Renders the default
// slot only when there is data to show. Each state keeps the frame it sits in.
import AppIcon from './AppIcon.vue'

withDefaults(
  defineProps<{
    loading: boolean
    error: string | null
    empty?: boolean
    emptyTitle?: string
    emptyText?: string
    /** Skeleton rows while loading. */
    rows?: number
  }>(),
  { rows: 3 },
)
defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="error" class="p-3">
    <div class="notice tone-danger mb-0" role="alert">
      <AppIcon name="alert" class="notice-icon" />
      <div class="notice-content">
        <span class="notice-title">Could not load this</span>
        {{ error }}
      </div>
      <button type="button" class="btn btn-sm btn-secondary" @click="$emit('retry')">Try again</button>
    </div>
  </div>
  <div v-else-if="loading" class="skeleton" aria-busy="true" aria-live="polite">
    <span class="visually-hidden">Loading</span>
    <span v-for="n in rows * 2" :key="n" class="skeleton-line" aria-hidden="true"></span>
  </div>
  <div v-else-if="empty" class="empty-state">
    <AppIcon name="inbox" :size="24" class="empty-state-icon" />
    <p class="empty-state-title">{{ emptyTitle ?? 'Nothing here' }}</p>
    <p v-if="emptyText" class="empty-state-text">{{ emptyText }}</p>
    <slot name="empty-action" />
  </div>
  <slot v-else />
</template>
