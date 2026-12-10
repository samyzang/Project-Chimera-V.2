<script setup lang="ts">
// A decision recorded with the deciding human's name (approve, reject, verify,
// confirm a step, mark done). The default slot explains what the decision does;
// the `fields` slot holds any extra inputs. Nothing is sent until the user
// presses the confirm button with a name filled in.
import { computed, ref, useId } from 'vue'
import { operatorName, rememberOperator } from '../lib/operator'
import AppIcon from './AppIcon.vue'
import ModalDialog from './ModalDialog.vue'

const props = withDefaults(
  defineProps<{
    title: string
    confirmLabel: string
    variant?: 'primary' | 'success' | 'danger'
    busy?: boolean
    error?: string | null
    /** Extra validation from the caller: the reason the button is disabled, or null. */
    blocker?: string | null
    size?: 'sm' | 'md' | 'lg'
    nameHint?: string
  }>(),
  { variant: 'primary', busy: false, error: null, blocker: null, size: 'md', nameHint: 'Recorded as the person who decided.' },
)
const emit = defineEmits<{ close: []; confirm: [name: string] }>()

const formId = useId()
const name = ref(operatorName.value)
const disabled = computed(() => props.busy || !name.value.trim() || props.blocker !== null)

function submit(): void {
  if (disabled.value) return
  rememberOperator(name.value)
  emit('confirm', name.value.trim())
}
</script>

<template>
  <ModalDialog :title="title" :size="size" @close="emit('close')">
    <form :id="formId" @submit.prevent="submit">
      <slot />
      <slot name="fields" />
      <div class="mt-3">
        <label class="field-label required" :for="`${formId}-name`">Your name</label>
        <input
          :id="`${formId}-name`"
          v-model="name"
          class="input"
          autocomplete="name"
          maxlength="255"
          data-test="decider-name"
        />
        <div class="field-hint">{{ nameHint }}</div>
      </div>
      <div v-if="error" class="notice tone-danger mt-3 mb-0" role="alert">
        <AppIcon name="alert" class="notice-icon" />
        <div class="notice-content">{{ error }}</div>
      </div>
    </form>
    <template #footer>
      <span v-if="blocker" class="text-secondary small me-auto">{{ blocker }}</span>
      <button type="button" class="btn btn-secondary" :data-autofocus="variant === 'danger' ? '' : undefined" @click="emit('close')">Cancel</button>
      <button type="submit" :form="formId" class="btn" :class="variant === 'danger' ? 'btn-danger' : 'btn-primary'" :disabled="disabled" data-test="confirm-decision">
        {{ confirmLabel }}
      </button>
    </template>
  </ModalDialog>
</template>
