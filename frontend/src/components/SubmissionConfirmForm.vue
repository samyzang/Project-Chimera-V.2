<script setup lang="ts">
// Record that the user submitted an application themselves. The button stays
// disabled until the user ticks the confirmation; the service refuses as well.
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import type { SubmissionRecorded } from '../api/types'
import { submissionBlocker } from '../lib/submission'
import { useAction } from '../lib/useAsync'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  /** Pre-fills the id, e.g. from the application the user is looking at. */
  initialId?: string
  /** Show the pre-filled id read-only. */
  lockId?: boolean
}>()
const emit = defineEmits<{ recorded: [result: SubmissionRecorded] }>()

const applicationId = ref(props.initialId ?? '')
const userConfirmed = ref(false)
const recorded = ref<SubmissionRecorded | null>(null)
const action = useAction()

// A confirmation belongs to one application: changing the id clears it.
watch(applicationId, () => {
  userConfirmed.value = false
})

const blocker = computed(() =>
  submissionBlocker({ applicationId: applicationId.value, userConfirmed: userConfirmed.value }),
)

async function record(): Promise<void> {
  if (blocker.value) return
  recorded.value = null
  let result: SubmissionRecorded | null = null
  const ok = await action.run(async () => {
    result = await api.markSubmitted({
      applicationId: applicationId.value,
      userConfirmed: userConfirmed.value,
    })
  })
  if (ok && result) {
    recorded.value = result
    if (!props.lockId) applicationId.value = ''
    emit('recorded', result)
  }
}
</script>

<template>
  <form data-test="submission-form" @submit.prevent="record">
    <div class="mb-3">
      <label class="field-label" for="app-id">Application id</label>
      <input
        id="app-id"
        v-model="applicationId"
        class="input mono"
        placeholder="00000000-0000-0000-0000-000000000000"
        autocomplete="off"
        :readonly="lockId"
        data-test="application-id"
      />
      <div v-if="!lockId" class="field-hint">
        The id is shown on each application above, and is the folder name its draft was written to.
      </div>
    </div>
    <label class="check mb-3">
      <input v-model="userConfirmed" type="checkbox" class="check-input" data-test="confirm" />
      <span class="check-label">
        I submitted this application myself on the employer&rsquo;s site. Chimera did not submit it.
      </span>
    </label>
    <div v-if="action.error.value" class="notice tone-danger" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ action.error.value }}</div></div>
    <div v-if="recorded" class="notice tone-success" role="status">
      <AppIcon name="check" class="notice-icon" />
      <div class="notice-content">
        Recorded: application <span class="mono">{{ recorded.application_id }}</span> is now
        {{ recorded.status.toLowerCase() }}.
      </div>
    </div>
    <div class="d-flex align-items-center gap-3">
      <button
        type="submit"
        class="btn btn-primary"
        :disabled="blocker !== null || action.busy.value || (lockId && recorded !== null)"
        data-test="record"
      >
        Record my submission
      </button>
      <span v-if="blocker && applicationId" class="text-secondary small">{{ blocker }}</span>
    </div>
  </form>
</template>
