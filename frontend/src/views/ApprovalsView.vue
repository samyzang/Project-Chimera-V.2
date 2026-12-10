<script setup lang="ts">
// The approvals queue: one decision at a time, no bulk approve.
// Contract: POST /approvals/{id}/decision with chimera.core.hitl.ApprovalDecision.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import type {
  AnswerResponse,
  ApprovalDecision,
  ApprovalItem,
  ApprovalStatus,
  DecisionResponse,
} from '../api/types'
import { APPROVAL_STATUSES } from '../api/types'
import ClarificationAnswerForm from '../components/ClarificationAnswerForm.vue'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import {
  approvalStatusBadge,
  confidenceBar,
  formatDateTime,
  formatPercent,
  humanize,
  relativeTime,
} from '../lib/format'
import { refreshPendingCount } from '../lib/pending'
import { useAction, useAsync } from '../lib/useAsync'
import AppIcon from '../components/AppIcon.vue'

const statusFilter = ref<ApprovalStatus>('PENDING')
const workloadFilter = ref<string>('')

const workloads = useAsync(() => api.listWorkloads())
const approvals = useAsync(() =>
  api.listApprovals({ status: statusFilter.value, workload_id: workloadFilter.value || undefined }),
)
watch([statusFilter, workloadFilter], () => void approvals.reload())

const items = computed<ApprovalItem[]>(() => approvals.data.value?.items ?? [])
const flaggedCount = computed(() => items.value.filter((i) => i.needs_human).length)
const selectedId = ref<string | null>(null)
const selected = computed(() => items.value.find((i) => i.approval_id === selectedId.value) ?? null)
const isPending = computed(() => selected.value?.status === 'PENDING')
const isQuestion = computed(() => selected.value?.purpose === 'clarification')

watch(items, (list) => {
  if (!list.some((i) => i.approval_id === selectedId.value)) {
    selectedId.value = list[0]?.approval_id ?? null
  }
})

// Review time: measured from when the item was opened; the reviewer may correct it.
const openedAt = ref(Date.now())
const now = ref(Date.now())
const minutesOverride = ref<number | null>(null)
let timer: number | undefined
onMounted(() => {
  timer = window.setInterval(() => (now.value = Date.now()), 15000)
})
onBeforeUnmount(() => window.clearInterval(timer))
const elapsedMinutes = computed(() => Math.round(((now.value - openedAt.value) / 60000) * 10) / 10)
const reviewMinutes = computed({
  get: () => minutesOverride.value ?? elapsedMinutes.value,
  set: (v: number) => (minutesOverride.value = Number.isFinite(v) && v >= 0 ? v : 0),
})

const editing = ref(false)
const editedText = ref('')
const note = ref('')
const confirmReject = ref(false)
const lastResult = ref<{ company: string; result: DecisionResponse } | null>(null)
const lastAnswer = ref<{ company: string; result: AnswerResponse } | null>(null)
const decision = useAction()

watch(selectedId, () => {
  openedAt.value = Date.now()
  now.value = Date.now()
  minutesOverride.value = null
  editing.value = false
  editedText.value = ''
  note.value = ''
  decision.error.value = null
})

function startEdit(): void {
  editedText.value = selected.value?.draft ?? ''
  editing.value = true
}

const editUnchanged = computed(() => editedText.value === (selected.value?.draft ?? ''))
const editEmpty = computed(() => !editedText.value.trim())

async function submit(action: ApprovalDecision['action']): Promise<void> {
  const item = selected.value
  if (!item || item.status !== 'PENDING') return
  const common = { note: note.value.trim() || null, minutes_spent: reviewMinutes.value }
  let body: ApprovalDecision
  if (action === 'edit') {
    if (editEmpty.value) return
    body = { action: 'edit', edited_output: editedText.value, ...common }
  } else {
    body = { action, ...common }
  }
  let response: DecisionResponse | null = null
  const ok = await decision.run(async () => {
    response = await api.decide(item.approval_id, body)
  })
  confirmReject.value = false
  if (ok && response) {
    lastAnswer.value = null
    lastResult.value = { company: item.company, result: response }
    await advanceFrom(item)
  }
}

async function advanceFrom(item: ApprovalItem): Promise<void> {
  const index = items.value.findIndex((i) => i.approval_id === item.approval_id)
  await approvals.reload()
  const next = items.value[Math.min(index, items.value.length - 1)]
  selectedId.value = next?.approval_id ?? null
  void refreshPendingCount()
}

async function onAnswered(response: AnswerResponse): Promise<void> {
  const item = selected.value
  if (!item) return
  lastResult.value = null
  lastAnswer.value = { company: item.company, result: response }
  await advanceFrom(item)
}

const decidedLabel: Record<ApprovalStatus, string> = {
  PENDING: 'pending',
  APPROVED: 'approved',
  EDITED: 'approved with your edit',
  REJECTED: 'rejected',
  EXPIRED: 'expired',
}

function select(item: ApprovalItem): void {
  selectedId.value = item.approval_id
}
</script>

<template>
  <header class="page-head">
    <div class="page-head-text">
      <h1 class="page-title">Approvals</h1>
      <p class="page-lede">Every draft waits here for your decision. Nothing is sent until you approve it.</p>
    </div>
    <div class="page-tools">
        <div>
          <label class="field-label" for="approval-status">Status</label>
          <select id="approval-status" v-model="statusFilter" class="select input-sm w-auto">
            <option v-for="s in APPROVAL_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="approval-workload">Workload</label>
          <select id="approval-workload" v-model="workloadFilter" class="select input-sm" style="max-width: 18rem">
            <option value="">All workloads</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">
              {{ w.company }} &middot; {{ w.role }}
            </option>
          </select>
        </div>
        <button
          type="button"
          class="btn btn-secondary btn-sm btn-icon"
          aria-label="Refresh approvals"
          data-tip="Refresh approvals"
          :disabled="approvals.loading.value"
          @click="approvals.reload()"
        >
          <AppIcon name="refresh" :size="18" />
        </button>
    </div>
  </header>

  <div v-if="lastResult" class="notice" :class="lastResult.result.resume_queued ? 'tone-success' : 'tone-warning'" role="status">
    <AppIcon :name="lastResult.result.resume_queued ? 'check' : 'alert'" class="notice-icon" />
    <div class="notice-content">
      <strong>{{ lastResult.company }}:</strong>
      {{ decidedLabel[lastResult.result.status] }} (task {{ humanize(lastResult.result.task_status) }}).
      <span v-if="lastResult.result.resume_queued">The swarm run resumes in a worker.</span>
      <span v-else>The decision is saved, but the resume could not be queued. Check that the worker and Redis are running.</span>
      <span v-if="lastResult.result.material_edit"> Your edit was material and counts as a correction.</span>
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="lastResult = null">
      <AppIcon name="close" :size="16" />
    </button>
  </div>

  <div v-if="lastAnswer" class="notice" :class="lastAnswer.result.rerun_queued ? 'tone-success' : 'tone-warning'" role="status" data-test="answer-result">
    <AppIcon :name="lastAnswer.result.rerun_queued ? 'check' : 'alert'" class="notice-icon" />
    <div class="notice-content">
      <strong>{{ lastAnswer.company }}:</strong> your answer is recorded and the question is closed.
      <span v-if="lastAnswer.result.rerun_queued">
        A re-run was queued (task <span class="mono">{{ lastAnswer.result.rerun_task_id }}</span>).
        Its draft will come back here for your review; nothing is sent until you approve it.
      </span>
      <span v-else>
        The re-run task <span class="mono">{{ lastAnswer.result.rerun_task_id }}</span> was created but
        could not be queued. Check that the worker and Redis are running.
      </span>
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="lastAnswer = null">
      <AppIcon name="close" :size="16" />
    </button>
  </div>

  <div class="split">
    <section class="panel glass-panel split-sticky" aria-labelledby="queue-title">
      <div class="panel-header">
        <h2 id="queue-title" class="panel-title">
          {{ humanize(statusFilter) }} <span class="count-label">({{ items.length }})</span>
        </h2>
        <div v-if="statusFilter === 'PENDING' && flaggedCount" class="panel-actions">
          <span class="pill solid tone-danger">{{ flaggedCount }} need you</span>
        </div>
      </div>
      <StateBlock
        :loading="approvals.loading.value && !approvals.data.value"
        :error="approvals.error.value"
        :empty="items.length === 0"
        :empty-title="statusFilter === 'PENDING' ? 'No drafts waiting' : 'No approvals in this state'"
        empty-text="Drafts appear here when a swarm reaches a human approval step."
        @retry="approvals.reload()"
      >
        <ul class="list" aria-label="Approval queue">
          <li v-for="item in items" :key="item.approval_id">
            <button
              type="button"
              class="list-item"
              :class="{ active: item.approval_id === selectedId, flagged: item.needs_human }"
              :aria-current="item.approval_id === selectedId ? 'true' : undefined"
              @click="select(item)"
            >
              <span class="d-flex align-items-center flex-wrap gap-2">
                <span v-if="item.purpose === 'clarification' && item.status === 'PENDING'" class="pill solid tone-info">Question</span>
                <span v-else-if="item.needs_human" class="pill solid tone-danger">Needs you</span>
                <span v-else-if="item.status === 'PENDING'" class="pill tone-info">Ready for review</span>
                <span v-else class="pill" :class="approvalStatusBadge[item.status]">{{ humanize(item.status) }}</span>
                <span v-if="item.swarm_flagged" class="pill solid tone-notice">Swarm flag</span>
                <span class="text-xs text-muted ms-auto text-nowrap">{{ relativeTime(item.created_at) }}</span>
              </span>
              <span class="d-block list-item-title text-truncate mt-1">{{ item.company }}</span>
              <span class="d-block text-secondary text-truncate">
                <template v-if="item.purpose === 'clarification'">Asks: {{ item.draft ?? 'a question' }}</template>
                <template v-else>{{ item.action ?? item.node_id }}</template>
              </span>
              <span v-if="item.purpose !== 'clarification'" class="d-flex align-items-center gap-2 mt-2 text-xs">
                <span class="text-muted">Confidence</span>
                <span class="meter" aria-hidden="true">
                  <span
                    class="meter-fill d-block"
                    :class="confidenceBar(item.confidence)"
                    :style="{ width: `${Math.round((item.confidence ?? 0) * 100)}%` }"
                  ></span>
                </span>
                <span class="tabular fw-medium">{{ formatPercent(item.confidence) }}</span>
              </span>
            </button>
          </li>
        </ul>
      </StateBlock>
    </section>

    <section v-if="!selected" class="panel glass-panel" aria-label="Approval detail">
      <div class="empty-state">
        <AppIcon name="inbox" :size="24" class="empty-state-icon" />
        <p class="empty-state-title">Nothing selected</p>
        <p class="empty-state-text">Select an approval in the queue to review it.</p>
      </div>
    </section>
    <section v-else class="panel glass-panel" aria-labelledby="detail-title">
      <div class="panel-header">
        <div class="min-w-0">
          <h2 id="detail-title" class="panel-title text-truncate">{{ selected.company }}</h2>
          <div class="text-xs text-muted mono">{{ selected.node_id }}</div>
        </div>
        <div class="panel-actions">
          <span class="pill" :class="approvalStatusBadge[selected.status]">{{ humanize(selected.status) }}</span>
        </div>
      </div>

      <div v-if="selected.swarm_flagged" class="band tone-notice" data-test="swarm-flag">
        <span class="d-flex align-items-center gap-2">
          <span class="pill solid tone-notice">Swarm flag</span>
          <strong class="band-title">The swarm itself flagged this.</strong>
        </span>
        <div class="mt-1">{{ selected.swarm_reason || 'The swarm gave no reason.' }}</div>
        <div class="text-xs text-secondary mt-1">
          This is a hard flag: the review gate never clears it, whatever the confidence.
        </div>
      </div>
      <div v-if="isQuestion" class="band tone-info">
        <strong class="band-title">The swarm needs an answer before it can continue.</strong>
        <div class="mt-1">
          Answer the question below. The task then re-runs with your answer, and the new draft
          comes back here for review.
        </div>
      </div>
      <div v-else-if="selected.needs_human" class="band tone-danger">
        <span class="d-flex align-items-center gap-2">
          <span class="pill solid tone-danger">Needs you</span>
          <strong class="band-title">Flagged for full review.</strong>
        </span>
        <div class="mt-1">{{ selected.reason || 'The review gate flagged this draft for full review.' }}</div>
      </div>
      <div v-else-if="selected.reason" class="band">
        <span class="text-secondary text-xs">Reviewer notes from the swarm</span>
        <div>{{ selected.reason }}</div>
      </div>

      <div class="panel-body">
        <dl class="dl">
          <template v-if="isQuestion">
            <dt>Purpose</dt>
            <dd>Clarification question from the swarm</dd>
          </template>
          <template v-else>
            <dt>Approving does</dt>
            <dd class="fw-medium">{{ selected.action ?? '—' }}</dd>
          </template>
          <dt>Recipient</dt>
          <dd>{{ selected.recipient ?? '—' }}</dd>
          <dt>Confidence</dt>
          <dd>
            <span v-if="isQuestion" class="text-secondary">not applicable to a question</span>
            <template v-else>
              <span :class="selected.confidence === null ? 'text-secondary' : 'fw-medium tabular'">
                {{ selected.confidence === null ? 'none reported' : formatPercent(selected.confidence) }}
              </span>
              <span v-if="!selected.needs_human" class="text-secondary"> &middot; "Ready" still means ready for your review.</span>
            </template>
          </dd>
          <dt>Created</dt>
          <dd>{{ formatDateTime(selected.created_at) }}</dd>
          <dt>Expires</dt>
          <dd>
            {{ formatDateTime(selected.expires_at) }}
            <span v-if="selected.expires_at" class="text-secondary">({{ relativeTime(selected.expires_at) }})</span>
          </dd>
          <dt>Task</dt>
          <dd class="mono">{{ selected.task_id }}</dd>
        </dl>
      </div>

      <div class="panel-body">
        <div class="d-flex flex-wrap align-items-baseline gap-2 mb-2">
          <h3 class="section-label mb-0">{{ isQuestion ? 'The swarm asks' : editing ? 'Your edited version' : 'Draft' }}</h3>
          <span v-if="editing" class="ms-auto text-xs text-secondary">
            Your text is what gets sent, plus the AI disclosure label where required.
          </span>
        </div>
        <textarea
          v-if="editing"
          v-model="editedText"
          class="input"
          rows="12"
          aria-label="Edited draft"
        ></textarea>
        <div v-else-if="selected.draft" class="draft-text">{{ selected.draft }}</div>
        <p v-else class="text-secondary">{{ isQuestion ? 'The swarm sent no question text.' : 'This approval carries no draft text.' }}</p>
      </div>

      <div v-if="isPending && isQuestion" class="panel-body">
        <ClarificationAnswerForm
          :key="selected.approval_id"
          v-model:minutes="reviewMinutes"
          :item="selected"
          @answered="onAnswered"
          @reject="confirmReject = true"
        />
      </div>
      <div v-else-if="isPending" class="panel-body">
        <div class="row g-2 mb-3">
          <div class="col-md-9">
            <label class="field-label" for="note">Note (optional)</label>
            <input id="note" v-model="note" class="input" placeholder="Why, for the record" />
          </div>
          <div class="col-md-3">
            <label class="field-label" for="minutes">Review time (min)</label>
            <input id="minutes" v-model.number="reviewMinutes" type="number" min="0" step="0.5" class="input" />
          </div>
        </div>
        <div v-if="decision.error.value" class="notice tone-danger" role="alert">
          <AppIcon name="alert" class="notice-icon" />
          <div class="notice-content">{{ decision.error.value }}</div>
        </div>
        <div class="d-flex flex-wrap gap-2">
          <template v-if="!editing">
            <button type="button" class="btn btn-primary" :disabled="decision.busy.value" @click="submit('approve')">
              <span v-if="decision.busy.value" class="spinner" aria-hidden="true"></span>
              Approve
            </button>
            <button type="button" class="btn btn-secondary" :disabled="decision.busy.value" @click="startEdit">
              Edit, then approve
            </button>
          </template>
          <template v-else>
            <button
              type="button"
              class="btn btn-primary"
              :disabled="decision.busy.value || editEmpty || editUnchanged"
              :title="editUnchanged ? 'Change the text, or approve the draft as it is' : ''"
              @click="submit('edit')"
            >
              Approve edited version
            </button>
            <button type="button" class="btn btn-quiet" :disabled="decision.busy.value" @click="editing = false">
              Cancel edit
            </button>
          </template>
          <button
            type="button"
            class="btn btn-danger-quiet ms-auto"
            :disabled="decision.busy.value"
            @click="confirmReject = true"
          >
            Reject&hellip;
          </button>
        </div>
        <p v-if="!editing && selected.action" class="field-hint mt-2">
          Approve does: {{ selected.action }}<span v-if="selected.recipient"> to {{ selected.recipient }}</span>.
        </p>
      </div>
      <div v-else class="panel-body text-secondary">
        This approval is {{ decidedLabel[selected.status] }}; there is nothing to decide.
      </div>
    </section>
  </div>

  <ModalDialog v-if="confirmReject && selected" :title="isQuestion ? 'Reject instead of answering?' : 'Reject this draft?'" size="sm" @close="confirmReject = false">
    <p>
      Nothing is sent. The task for <strong>{{ selected.company }}</strong> is marked rejected<span v-if="isQuestion">
      and does not re-run</span>.
    </p>
    <label class="field-label" for="reject-note">Reason (optional)</label>
    <textarea id="reject-note" v-model="note" class="input" rows="3"></textarea>
    <template #footer>
      <button type="button" class="btn btn-secondary" data-autofocus @click="confirmReject = false">Cancel</button>
      <button type="button" class="btn btn-danger" :disabled="decision.busy.value" @click="submit('reject')">
        Reject
      </button>
    </template>
  </ModalDialog>
</template>
