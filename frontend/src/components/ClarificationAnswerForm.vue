<script setup lang="ts">
// Answer a swarm's clarification question (POST /approvals/{id}/answer).
// Answering closes the question and queues a fresh run of the task with the
// answer; that run's draft comes back to the approvals queue for review.
import { computed, ref } from 'vue'
import { api } from '../api'
import type { AnswerResponse, ApprovalItem } from '../api/types'
import { ANSWER_MAX, answerBlocker, answerRequestBody } from '../lib/answer'
import { operatorName, rememberOperator } from '../lib/operator'
import { useAction } from '../lib/useAsync'

const props = defineProps<{ item: ApprovalItem }>()
/** Review time in minutes, measured by the queue; the user may correct it. */
const minutes = defineModel<number>('minutes', { required: true })
const emit = defineEmits<{ answered: [response: AnswerResponse]; reject: [] }>()

const answer = ref('')
const answeredBy = ref(operatorName.value || 'owner')
const action = useAction()
const blocker = computed(() => answerBlocker({ answer: answer.value, answeredBy: answeredBy.value }))

async function submit(): Promise<void> {
  if (blocker.value) return
  const body = answerRequestBody({
    answer: answer.value,
    answeredBy: answeredBy.value,
    minutesSpent: minutes.value,
  })
  let response: AnswerResponse | null = null
  const ok = await action.run(async () => {
    response = await api.answer(props.item.approval_id, body)
  })
  if (ok && response) {
    if (answeredBy.value.trim() !== 'owner') rememberOperator(answeredBy.value)
    emit('answered', response)
  }
}
</script>

<template>
  <form data-test="answer-form" @submit.prevent="submit">
    <label class="form-label required" for="clar-answer">Your answer</label>
    <textarea
      id="clar-answer"
      v-model="answer"
      class="form-control"
      rows="5"
      :maxlength="ANSWER_MAX"
      placeholder="Answer the question so the swarm can redo the task"
      data-test="answer-text"
    ></textarea>
    <div class="form-hint">
      The task re-runs with your answer. Its new draft starts flagged and comes back here for your
      review; nothing is sent because you answered.
    </div>
    <div class="row g-2 mt-1">
      <div class="col-md-8">
        <label class="form-label" for="clar-by">Answered by</label>
        <input id="clar-by" v-model="answeredBy" class="form-control" maxlength="120" autocomplete="name" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="clar-min">Time spent (min)</label>
        <input id="clar-min" v-model.number="minutes" type="number" min="0" step="0.5" class="form-control" />
      </div>
    </div>
    <div v-if="action.error.value" class="alert alert-danger mt-3 mb-0" role="alert">{{ action.error.value }}</div>
    <div class="d-flex flex-wrap align-items-center gap-2 mt-3">
      <button type="submit" class="btn btn-primary" :disabled="blocker !== null || action.busy.value" data-test="send-answer">
        Send answer and re-run
      </button>
      <span v-if="blocker && answer" class="text-secondary small">{{ blocker }}</span>
      <button type="button" class="btn btn-outline-danger ms-auto" :disabled="action.busy.value" @click="emit('reject')">
        Reject instead
      </button>
    </div>
  </form>
</template>
