<script setup lang="ts">
// A Vue-owned modal on glass. Focus moves in on open (to [data-autofocus] when
// present, else the first control), Tab stays inside, Escape and the scrim
// close it, and focus returns to whatever opened it.
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { focusables, trapTab } from '../lib/focus'
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{ title: string; size?: 'sm' | 'md' | 'lg' }>(), { size: 'md' })
const emit = defineEmits<{ close: [] }>()

const titleId = useId()
const panel = ref<HTMLElement | null>(null)
let opener: HTMLElement | null = null

function onKey(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.stopPropagation()
    emit('close')
  } else if (panel.value) {
    trapTab(event, panel.value)
  }
}

onMounted(async () => {
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  document.addEventListener('keydown', onKey)
  await nextTick()
  const root = panel.value
  if (!root) return
  const preferred = root.querySelector<HTMLElement>('[data-autofocus]')
  const body = root.querySelector<HTMLElement>('.dialog-body')
  const target = preferred ?? (body ? focusables(body)[0] : undefined) ?? focusables(root)[0]
  target?.focus()
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey)
  if (opener?.isConnected) opener.focus()
})
</script>

<template>
  <Teleport to="body">
    <div class="dialog-backdrop"></div>
    <div class="dialog-wrap" @click.self="emit('close')">
      <div
        ref="panel"
        class="dialog glass-chrome"
        :class="{ 'dialog-sm': size === 'sm', 'dialog-lg': size === 'lg' }"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="titleId"
      >
        <div class="dialog-header">
          <h2 :id="titleId" class="dialog-title">{{ title }}</h2>
          <button type="button" class="btn btn-quiet btn-icon" aria-label="Close dialog" data-tip="Close" @click="emit('close')">
            <AppIcon name="close" />
          </button>
        </div>
        <div class="dialog-body">
          <slot />
        </div>
        <div v-if="$slots.footer" class="dialog-footer">
          <slot name="footer" />
        </div>
      </div>
    </div>
  </Teleport>
</template>
