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
  <div class="page-header d-print-none">
    <div class="container-xl">
      <div class="row g-2 align-items-center">
        <div class="col">
          <h2 class="page-title">Approvals</h2>
          <div class="text-secondary mt-1">
            Every draft waits here for your decision. Nothing is sent until you approve it.
          </div>
        </div>
        <div class="col-auto d-flex gap-2 align-items-center">
          <select v-model="statusFilter" class="form-select form-select-sm w-auto" aria-label="Status">
            <option v-for="s in APPROVAL_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
          </select>
          <select v-model="workloadFilter" class="form-select form-select-sm w-auto" style="max-width: 18rem" aria-label="Workload">
            <option value="">All workloads</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">
              {{ w.company }} &middot; {{ w.role }}
            </option>
          </select>
          <button type="button" class="btn btn-sm" :disabled="approvals.loading.value" @click="approvals.reload()">
            Refresh
          </button>
        </div>
      </div>
    </div>
  </div>

  <div class="page-body">
    <div class="container-xl">
      <div v-if="lastResult" class="alert alert-dismissible" :class="lastResult.result.resume_queued ? 'alert-success' : 'alert-warning'" role="status">
        <div>
          <strong>{{ lastResult.company }}:</strong>
          {{ decidedLabel[lastResult.result.status] }} (task {{ humanize(lastResult.result.task_status) }}).
          <span v-if="lastResult.result.resume_queued">The swarm run resumes in a worker.</span>
          <span v-else>The decision is saved, but the resume could not be queued. Check that the worker and Redis are running.</span>
          <span v-if="lastResult.result.material_edit"> Your edit was material and counts as a correction.</span>
        </div>
        <button type="button" class="btn-close" aria-label="Dismiss" @click="lastResult = null"></button>
      </div>

      <div v-if="lastAnswer" class="alert alert-dismissible" :class="lastAnswer.result.rerun_queued ? 'alert-success' : 'alert-warning'" role="status" data-test="answer-result">
        <div>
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
        <button type="button" class="btn-close" aria-label="Dismiss" @click="lastAnswer = null"></button>
      </div>

      <div class="row g-3">
        <div class="col-lg-5">
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">
                {{ humanize(statusFilter) }}
                <span class="text-secondary fw-normal">({{ items.length }})</span>
              </h3>
              <div v-if="statusFilter === 'PENDING' && flaggedCount" class="card-actions">
                <span class="badge bg-red-lt">{{ flaggedCount }} need you</span>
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
              <div class="list-group list-group-flush">
                <div
                  v-for="item in items"
                  :key="item.approval_id"
                  class="list-group-item queue-item"
                  :class="{ active: item.approval_id === selectedId, flagged: item.needs_human }"
                  role="button"
                  tabindex="0"
                  @click="select(item)"
                  @keydown.enter="select(item)"
                >
                  <div class="d-flex align-items-center gap-2">
                    <span v-if="item.purpose === 'clarification' && item.status === 'PENDING'" class="badge bg-azure text-azure-fg">Question</span>
                    <span v-else-if="item.needs_human" class="badge bg-red text-red-fg">Needs you</span>
                    <span v-else-if="item.status === 'PENDING'" class="badge bg-azure-lt">Ready for review</span>
                    <span v-else class="badge" :class="approvalStatusBadge[item.status]">{{ humanize(item.status) }}</span>
                    <span v-if="item.swarm_flagged" class="badge bg-orange text-orange-fg" title="The swarm raised this flag itself">Swarm flag</span>
                    <strong class="text-truncate">{{ item.company }}</strong>
                    <span class="ms-auto text-secondary small text-nowrap">{{ relativeTime(item.created_at) }}</span>
                  </div>
                  <div class="text-secondary small mt-1 text-truncate">
                    <template v-if="item.purpose === 'clarification'">Asks: {{ item.draft ?? 'a question' }}</template>
                    <template v-else>{{ item.action ?? item.node_id }}</template>
                  </div>
                  <div v-if="item.purpose !== 'clarification'" class="d-flex align-items-center gap-2 mt-1 small">
                    <span class="text-secondary">Confidence</span>
                    <div class="progress progress-sm flex-fill" style="max-width: 8rem">
                      <div
                        class="progress-bar"
                        :class="confidenceBar(item.confidence)"
                        :style="{ width: `${Math.round((item.confidence ?? 0) * 100)}%` }"
                      ></div>
                    </div>
                    <span>{{ formatPercent(item.confidence) }}</span>
                  </div>
                </div>
              </div>
            </StateBlock>
          </div>
        </div>

        <div class="col-lg-7">
          <div v-if="!selected" class="card">
            <div class="card-body text-secondary">Select an approval to review it.</div>
          </div>
          <div v-else class="card">
            <div class="card-header">
              <div class="min-w-0">
                <h3 class="card-title text-truncate">{{ selected.company }}</h3>
                <div class="text-secondary small mono">{{ selected.node_id }}</div>
              </div>
              <div class="card-actions">
                <span class="badge" :class="approvalStatusBadge[selected.status]">{{ humanize(selected.status) }}</span>
              </div>
            </div>

            <div v-if="selected.swarm_flagged" class="card-body border-bottom bg-orange-lt" data-test="swarm-flag">
              <div class="d-flex align-items-center gap-2">
                <span class="badge bg-orange text-orange-fg">Swarm flag</span>
                <strong>The swarm itself flagged this.</strong>
              </div>
              <div class="mt-1">{{ selected.swarm_reason || 'The swarm gave no reason.' }}</div>
              <div class="small text-secondary mt-1">
                This is a hard flag: the review gate never clears it, whatever the confidence.
              </div>
            </div>
            <div v-if="isQuestion" class="card-body border-bottom bg-azure-lt">
              <strong>The swarm needs an answer before it can continue.</strong>
              <div class="small mt-1">
                Answer the question below. The task then re-runs with your answer, and the new draft
                comes back here for review.
              </div>
            </div>
            <div v-else-if="selected.needs_human" class="card-body border-bottom bg-red-lt">
              <div class="d-flex gap-2">
                <strong class="text-red">Flagged: needs you.</strong>
              </div>
              <div class="mt-1">{{ selected.reason || 'The review gate flagged this draft for full review.' }}</div>
            </div>
            <div v-else-if="selected.reason" class="card-body border-bottom">
              <div class="text-secondary small">Reviewer notes from the swarm</div>
              <div>{{ selected.reason }}</div>
            </div>

            <div class="card-body border-bottom">
              <dl class="row mb-0 small">
                <template v-if="isQuestion">
                  <dt class="col-sm-3">Purpose</dt>
                  <dd class="col-sm-9">Clarification question from the swarm</dd>
                </template>
                <template v-else>
                  <dt class="col-sm-3">Approving does</dt>
                  <dd class="col-sm-9">{{ selected.action ?? '—' }}</dd>
                </template>
                <dt class="col-sm-3">Recipient</dt>
                <dd class="col-sm-9">{{ selected.recipient ?? '—' }}</dd>
                <dt class="col-sm-3">Confidence</dt>
                <dd class="col-sm-9">
                  <span v-if="isQuestion" class="text-secondary">not applicable to a question</span>
                  <template v-else>
                  <span :class="selected.confidence === null ? 'text-secondary' : ''">
                    {{ selected.confidence === null ? 'none reported' : formatPercent(selected.confidence) }}
                  </span>
                  <span v-if="!selected.needs_human" class="text-secondary"> &middot; "Ready" still means ready for your review.</span>
                  </template>
                </dd>
                <dt class="col-sm-3">Created</dt>
                <dd class="col-sm-9">{{ formatDateTime(selected.created_at) }}</dd>
                <dt class="col-sm-3">Expires</dt>
                <dd class="col-sm-9">
                  {{ formatDateTime(selected.expires_at) }}
                  <span v-if="selected.expires_at" class="text-secondary">({{ relativeTime(selected.expires_at) }})</span>
                </dd>
                <dt class="col-sm-3">Task</dt>
                <dd class="col-sm-9 mono">{{ selected.task_id }}</dd>
              </dl>
            </div>

            <div class="card-body border-bottom">
              <div class="d-flex align-items-center mb-2">
                <h4 class="mb-0">{{ isQuestion ? 'The swarm asks' : editing ? 'Your edited version' : 'Draft' }}</h4>
                <span v-if="editing" class="ms-auto small text-secondary">
                  Your text is what gets sent, plus the AI disclosure label where required.
                </span>
              </div>
              <textarea
                v-if="editing"
                v-model="editedText"
                class="form-control mono"
                rows="12"
                aria-label="Edited draft"
              ></textarea>
              <div v-else-if="selected.draft" class="draft-text border rounded p-3" :class="{ 'question-text': isQuestion }">{{ selected.draft }}</div>
              <div v-else class="text-secondary">{{ isQuestion ? 'The swarm sent no question text.' : 'This approval carries no draft text.' }}</div>
            </div>

            <div v-if="isPending && isQuestion" class="card-body">
              <ClarificationAnswerForm
                :key="selected.approval_id"
                v-model:minutes="reviewMinutes"
                :item="selected"
                @answered="onAnswered"
                @reject="confirmReject = true"
              />
            </div>
            <div v-else-if="isPending" class="card-body">
              <div class="row g-2 mb-3">
                <div class="col-md-9">
                  <label class="form-label" for="note">Note (optional)</label>
                  <input id="note" v-model="note" class="form-control" placeholder="Why, for the record" />
                </div>
                <div class="col-md-3">
                  <label class="form-label" for="minutes">Review time (min)</label>
                  <input id="minutes" v-model.number="reviewMinutes" type="number" min="0" step="0.5" class="form-control" />
                </div>
              </div>
              <div v-if="decision.error.value" class="alert alert-danger" role="alert">{{ decision.error.value }}</div>
              <div class="d-flex flex-wrap gap-2">
                <template v-if="!editing">
                  <button type="button" class="btn btn-success" :disabled="decision.busy.value" @click="submit('approve')">
                    Approve
                  </button>
                  <button type="button" class="btn btn-outline-primary" :disabled="decision.busy.value" @click="startEdit">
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
                  <button type="button" class="btn" :disabled="decision.busy.value" @click="editing = false">
                    Cancel edit
                  </button>
                </template>
                <button
                  type="button"
                  class="btn btn-outline-danger ms-auto"
                  :disabled="decision.busy.value"
                  @click="confirmReject = true"
                >
                  Reject
                </button>
              </div>
            </div>
            <div v-else class="card-body text-secondary">
              This approval is {{ decidedLabel[selected.status] }}; there is nothing to decide.
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <ModalDialog v-if="confirmReject && selected" :title="isQuestion ? 'Reject instead of answering?' : 'Reject this draft?'" size="sm" @close="confirmReject = false">
    <p class="mb-2">
      Nothing is sent. The task for <strong>{{ selected.company }}</strong> is marked rejected<span v-if="isQuestion">
      and does not re-run</span>.
    </p>
    <label class="form-label" for="reject-note">Reason (optional)</label>
    <textarea id="reject-note" v-model="note" class="form-control" rows="3"></textarea>
    <template #footer>
      <button type="button" class="btn" @click="confirmReject = false">Cancel</button>
      <button type="button" class="btn btn-danger" :disabled="decision.busy.value" @click="submit('reject')">
        Reject
      </button>
    </template>
  </ModalDialog>
</template>
