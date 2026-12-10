<script setup lang="ts">
// Page pattern: inbox (conversations on one side, the open conversation on the
// other). The advisor answers from Chimera's own findings, proposals and docs and
// cites them; it can queue public research, never change anything.
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '../../api'
import type { AdvisorMessage, AskOut, Uuid } from '../../api/types'
import AppIcon from '../../components/AppIcon.vue'
import StateBlock from '../../components/StateBlock.vue'
import UiNotice from '../../components/UiNotice.vue'
import { citationLabel, citationRoute, parseCitations } from '../../lib/advisor'
import { refreshAdvisorBudget, useAdvisorAction, useAdvisorBudget } from '../../lib/advisorStatus'
import { formatDateTime, relativeTime } from '../../lib/format'
import { useAsync } from '../../lib/useAsync'

const { budget, offByServer } = useAdvisorBudget()
const off = computed(() => offByServer.value || budget.data.value?.enabled === false)

const threads = useAsync(() => api.listAdvisorThreads())
const threadId = ref<Uuid | null>(null)
const thread = useAsync(async () => (threadId.value ? api.getAdvisorThread(threadId.value) : null), {
  immediate: false,
})
const messages = ref<AdvisorMessage[]>([])
/** Research outcome of the latest question, shown under its answer. */
const lastAsk = ref<AskOut | null>(null)

const log = ref<HTMLElement | null>(null)
async function scrollToEnd(): Promise<void> {
  await nextTick()
  if (log.value) log.value.scrollTop = log.value.scrollHeight
}

async function openThread(id: Uuid): Promise<void> {
  if (id === threadId.value && messages.value.length) return
  threadId.value = id
  lastAsk.value = null
  ask.error.value = null
  messages.value = []
  await thread.reload()
  messages.value = thread.data.value?.messages ?? []
  void scrollToEnd()
}

function newConversation(): void {
  threadId.value = null
  messages.value = []
  lastAsk.value = null
  ask.error.value = null
  question.value = ''
  void nextTick(() => document.getElementById('advisor-question')?.focus())
}

// --- asking ---------------------------------------------------------------------
const question = ref('')
const ask = useAdvisorAction()
const questionProblem = computed(() => {
  const q = question.value.trim()
  if (q.length < 3) return 'Type a question of at least 3 characters.'
  if (q.length > 4000) return 'Keep the question under 4,000 characters.'
  return null
})

async function send(): Promise<void> {
  if (questionProblem.value || ask.busy.value || off.value) return
  const text = question.value.trim()
  let result: AskOut | null = null
  const ok = await ask.run(async () => {
    result = await api.askAdvisor({ question: text, thread_id: threadId.value })
  })
  if (!ok || !result) return
  const r: AskOut = result
  question.value = ''
  threadId.value = r.thread_id
  messages.value = [...messages.value, r.question, r.answer]
  lastAsk.value = r
  void scrollToEnd()
  void threads.reload()
  if (r.research_run_id) refreshAdvisorBudget()
}

function onKey(event: KeyboardEvent): void {
  if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
    event.preventDefault()
    void send()
  }
}

watch(
  () => threads.data.value,
  (list) => {
    if (!threadId.value && !messages.value.length && list?.length) void openThread(list[0]!.id)
  },
)
</script>

<template>
  <div class="split advisor-ask">
    <section class="panel glass-panel split-sticky advisor-threads" aria-labelledby="threads-title">
      <div class="panel-header">
        <h2 id="threads-title" class="panel-title">Conversations</h2>
        <div class="panel-actions">
          <button type="button" class="btn btn-sm btn-secondary" data-test="new-conversation" @click="newConversation">
            New conversation
          </button>
        </div>
      </div>
      <StateBlock
        :source="threads"
        :empty="(threads.data.value ?? []).length === 0"
        empty-icon="advisor"
        empty-title="No conversations yet"
        empty-text="Ask the advisor a question to start one."
      >
        <ul class="list" aria-label="Conversations">
          <li v-for="t in threads.data.value ?? []" :key="t.id">
            <button
              type="button"
              class="list-item"
              :class="{ active: t.id === threadId }"
              :aria-current="t.id === threadId ? 'true' : undefined"
              @click="openThread(t.id)"
            >
              <span class="d-block fw-medium advisor-clamp">{{ t.title }}</span>
              <span class="d-block text-xs text-muted mt-1">{{ relativeTime(t.updated_at) }}</span>
            </button>
          </li>
        </ul>
      </StateBlock>
    </section>

    <section class="panel glass-panel" aria-labelledby="chat-title" data-test="advisor-chat">
      <div class="panel-header">
        <div class="min-w-0">
          <h2 id="chat-title" class="panel-title">{{ thread.data.value?.title && threadId ? thread.data.value.title : 'Ask the advisor' }}</h2>
          <div class="text-xs text-muted">
            Answers cite findings, proposals and Chimera&rsquo;s own docs. Asking for research queues a run within today&rsquo;s budget.
          </div>
        </div>
      </div>

      <StateBlock v-if="threadId && !messages.length" :source="thread" :rows="4" />
      <div
        v-else
        ref="log"
        class="panel-body advisor-log"
        role="log"
        aria-live="polite"
        aria-label="Conversation"
        tabindex="0"
      >
        <p v-if="!messages.length" class="text-secondary small mb-0">
          Ask about a finding, a dependency or a rule, for example &ldquo;Which open proposals touch an invariant?&rdquo; or
          &ldquo;Research whether our PDF library has a newer major release.&rdquo;
        </p>
        <article
          v-for="(m, i) in messages"
          :key="m.id"
          class="advisor-msg"
          :class="m.role === 'USER' ? 'from-user' : 'from-advisor'"
          :aria-label="m.role === 'USER' ? 'You asked' : 'The advisor answered'"
        >
          <div class="advisor-msg-meta text-xs">
            <span class="fw-medium">{{ m.role === 'USER' ? 'You' : 'Advisor' }}</span>
            <span class="text-muted">{{ formatDateTime(m.created_at) }}</span>
          </div>
          <div class="advisor-msg-body text-pre">{{ m.content }}</div>
          <ul v-if="parseCitations(m.citations).length" class="advisor-cites" aria-label="Cited">
            <li v-for="(c, ci) in parseCitations(m.citations)" :key="ci">
              <RouterLink v-if="citationRoute(c)" :to="citationRoute(c)!" class="advisor-cite">
                {{ citationLabel(c) }}
              </RouterLink>
              <span v-else class="advisor-cite is-static">
                {{ citationLabel(c) }}
              </span>
            </li>
          </ul>
          <div v-if="m.research_run_id" class="advisor-research text-xs mt-2">
            <AppIcon name="refresh" :size="14" />
            <span>
              Research run <span class="mono">{{ m.research_run_id.slice(0, 8) }}</span>
              <template v-if="i === messages.length - 1 && lastAsk && !lastAsk.research_queued"> was recorded but could not be queued. Check that the worker and Redis are running.</template>
              <template v-else> queued. New findings appear under <RouterLink to="/advisor/findings">Findings</RouterLink>; progress under <RouterLink to="/advisor/topics">Topics &amp; runs</RouterLink>.</template>
            </span>
          </div>
          <UiNotice
            v-if="m.role === 'ASSISTANT' && i === messages.length - 1 && lastAsk?.research_refused.length"
            tone="warning"
            class="mt-3 mb-0"
            role="status"
            data-test="research-refused"
          >
            <span class="notice-title">No research was started</span>
            <ul class="mb-0 ps-3">
              <li v-for="(reason, ri) in lastAsk.research_refused" :key="ri">{{ reason }}</li>
            </ul>
          </UiNotice>
        </article>
      </div>

      <form class="panel-body advisor-composer" @submit.prevent="send">
        <UiNotice v-if="ask.error.value" tone="danger" role="alert">{{ ask.error.value }}</UiNotice>
        <label class="field-label" for="advisor-question">Your question</label>
        <textarea
          id="advisor-question"
          v-model="question"
          class="input"
          rows="3"
          maxlength="4000"
          :disabled="ask.busy.value"
          aria-describedby="advisor-question-hint"
          @keydown="onKey"
        ></textarea>
        <div class="d-flex flex-wrap align-items-center gap-2 mt-2">
          <span id="advisor-question-hint" class="field-hint m-0">
            <template v-if="off">The advisor is off, so it cannot answer. See the note above.</template>
            <template v-else>Ctrl+Enter sends. Only public material is ever used as a research query.</template>
          </span>
          <button
            type="submit"
            class="btn btn-primary ms-auto"
            :disabled="ask.busy.value || off || questionProblem !== null"
            data-test="ask-send"
          >
            <span v-if="ask.busy.value" class="spinner" aria-hidden="true"></span>
            Ask the advisor
          </button>
        </div>
      </form>
    </section>
  </div>
</template>
