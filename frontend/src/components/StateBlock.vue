<script setup lang="ts">
// Loading, error and empty states for one data source. Renders the default
// slot only when there is data to show.
defineProps<{
  loading: boolean
  error: string | null
  empty?: boolean
  emptyTitle?: string
  emptyText?: string
}>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="error" class="alert alert-danger m-3" role="alert">
    <div class="d-flex align-items-start gap-3">
      <div class="flex-fill">
        <div class="alert-title">Could not load this</div>
        <div class="text-secondary">{{ error }}</div>
      </div>
      <button type="button" class="btn btn-sm" @click="$emit('retry')">Retry</button>
    </div>
  </div>
  <div v-else-if="loading" class="d-flex align-items-center gap-2 p-4 text-secondary">
    <span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span>
    Loading&hellip;
  </div>
  <div v-else-if="empty" class="empty py-5">
    <p class="empty-title">{{ emptyTitle ?? 'Nothing here' }}</p>
    <p v-if="emptyText" class="empty-subtitle text-secondary">{{ emptyText }}</p>
    <div class="empty-action"><slot name="empty-action" /></div>
  </div>
  <slot v-else />
</template>
