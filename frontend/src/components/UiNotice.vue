<script setup lang="ts">
// The one notice component: tone sets the colour and the default icon, so a
// warning is never shown without its icon. role, data-test and spacing
// classes fall through to the root element.
import AppIcon, { type IconName } from './AppIcon.vue'

export type NoticeTone = 'info' | 'success' | 'warning' | 'danger' | 'notice'

defineProps<{ tone: NoticeTone; icon?: IconName; dismissible?: boolean }>()
defineEmits<{ dismiss: [] }>()
</script>

<template>
  <div class="notice" :class="`tone-${tone}`">
    <AppIcon :name="icon ?? (tone === 'info' ? 'info' : tone === 'success' ? 'check' : 'alert')" class="notice-icon" />
    <div class="notice-content"><slot /></div>
    <slot name="action" />
    <button
      v-if="dismissible"
      type="button"
      class="btn btn-quiet btn-icon btn-sm"
      aria-label="Dismiss message"
      @click="$emit('dismiss')"
    >
      <AppIcon name="close" :size="16" />
    </button>
  </div>
</template>
