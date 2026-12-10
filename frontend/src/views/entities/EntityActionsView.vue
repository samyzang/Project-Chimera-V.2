<script setup lang="ts">
// Entity actions Chimera prepared, one decision at a time, and the checklist of
// steps only the human can do. Nothing is filed before the human approves.
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { api } from '../../api'
import type { ApproveActionOut, EntityAction, EntityActionStatus, HumanStep } from '../../api/types'
import { ENTITY_ACTION_STATUSES, OPEN_ENTITY_ACTION_STATUSES } from '../../api/types'
import ActionPayload from '../../components/ActionPayload.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { actionStatusBadge, formatDateTime, humanize, kindLabel, relativeTime } from '../../lib/format'
import { formatMoney } from '../../lib/money'
import { useEntities } from '../../lib/register'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const route = useRoute()
type Filter = 'open' | 'all' | EntityActionStatus
const filter = ref<Filter>('open')
const { entityName, byId: entitiesById, entities } = useEntities()

const actions = useAsync(() =>
  api.listEntityActions({
    status: (ENTITY_ACTION_STATUSES as readonly string[]).includes(filter.value)
      ? (filter.value as EntityActionStatus)
      : undefined,
  }),
)
watch(filter, () => void actions.reload())

const items = computed<EntityAction[]>(() => {
  const list = actions.data.value ?? []
  const shown = filter.value === 'open' ? list.filter((a) => OPEN_ENTITY_ACTION_STATUSES.includes(a.status)) : list
  // Proposed first (they wait for you), then the rest, oldest first.
  return [...shown].sort((a, b) => Number(b.status === 'PROPOSED') - Number(a.status === 'PROPOSED'))
})

const selectedId = ref<string | null>(typeof route.query.id === 'string' ? route.query.id : null)
const selected = computed(() => items.value.find((a) => a.id === selectedId.value) ?? null)
watch(items, (list) => {
  if (!list.some((a) => a.id === selectedId.value)) selectedId.value = list[0]?.id ?? null
})

const stepsOpen = computed(() => selected.value?.status === 'SUBMITTED' || selected.value?.status === 'WAITING_ON_HUMAN_STEP')
const stepsDone = (a: EntityAction): number => a.human_steps.filter((s) => s.done_at).length

// --- decisions --------------------------------------------------------------
const dialog = ref<{ kind: 'approve' | 'reject' } | { kind: 'step'; step: HumanStep } | null>(null)
const legalName = ref('')
const decision = useAction()
const notice = ref<{ tone: 'success' | 'warning'; text: string } | null>(null)

function open(kind: 'approve' | 'reject'): void {
  decision.error.value = null
  legalName.value = ''
  dialog.value = { kind }
}
function openStep(step: HumanStep): void {
  decision.error.value = null
  dialog.value = { kind: 'step', step }
}

const needsName = computed(() => selected.value?.kind === 'FORM')
const approveBlocker = computed(() =>
  needsName.value && !legalName.value.trim() ? 'Choose the legal name first.' : null,
)

async function confirm(name: string): Promise<void> {
  const a = selected.value
  const d = dialog.value
  if (!a || !d) return
  let approved: ApproveActionOut | null = null
  const ok = await decision.run(async () => {
    if (d.kind === 'approve') {
      approved = await api.approveEntityAction(a.id, {
        approved_by: name,
        legal_name: needsName.value ? legalName.value.trim() : null,
      })
    } else if (d.kind === 'reject') {
      await api.rejectEntityAction(a.id, name)
    } else if (d.kind === 'step') {
      await api.confirmStep(a.id, d.step.id, name)
    }
  })
  if (!ok) return
  dialog.value = null
  const label = `${kindLabel(a.kind)} for ${entityName(a.entity_id)}`
  if (d.kind === 'approve') {
    const queued = (approved as ApproveActionOut | null)?.submit_queued
    notice.value = queued
      ? { tone: 'success', text: `${label} approved by ${name}. A worker prepares the submission; your steps follow below.` }
      : { tone: 'warning', text: `${label} approved, but the submission could not be queued. Check that the worker and Redis are running.` }
  } else if (d.kind === 'reject') {
    notice.value = { tone: 'success', text: `${label} rejected by ${name}. Nothing was filed.` }
  } else {
    notice.value = { tone: 'success', text: `Step confirmed by ${name}.` }
  }
  await Promise.all([actions.reload(), entities.reload()])
}
</script>

<template>
  <div class="notice tone-info" role="note">
    <AppIcon name="person" class="notice-icon" />
    <div class="notice-content">
      <span class="notice-title">Some steps are yours alone</span>
      Chimera prepares filings and records your decisions. It never signs anything, never applies for an
      EIN as the responsible party, never makes a tax election, never completes bank identity checks
      (KYC), never acts as your SAM.gov entity administrator and never makes a size or socio-economic
      representation. Those steps appear in each action&rsquo;s checklist, marked <span class="only-you">Only you</span>, for you to do and confirm.
    </div>
  </div>

  <div v-if="notice" class="notice" :class="`tone-${notice.tone}`" role="status">
    <AppIcon :name="notice.tone === 'success' ? 'check' : 'alert'" class="notice-icon" />
    <div class="notice-content">{{ notice.text }}</div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="split">
    <section class="panel glass-panel split-sticky" aria-labelledby="actions-title">
      <div class="panel-header">
        <h2 id="actions-title" class="panel-title">Actions <span class="count-label">({{ items.length }})</span></h2>
        <div class="panel-actions">
          <label class="visually-hidden" for="action-filter">Status</label>
          <select id="action-filter" v-model="filter" class="select input-sm w-auto">
            <option value="open">Open</option>
            <option value="all">All</option>
            <option v-for="s in ENTITY_ACTION_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
          </select>
          <button
            type="button"
            class="btn btn-secondary btn-sm btn-icon"
            aria-label="Refresh actions"
            data-tip="Refresh actions"
            :disabled="actions.loading.value"
            @click="actions.reload()"
          >
            <AppIcon name="refresh" :size="18" />
          </button>
        </div>
      </div>
      <StateBlock
        :loading="actions.loading.value && !actions.data.value"
        :error="actions.error.value"
        :empty="items.length === 0"
        :empty-title="filter === 'open' ? 'Nothing waiting' : 'No actions in this state'"
        empty-text="Actions appear when an opportunity's entity plan is proposed, or a deadline or setup step comes up."
        @retry="actions.reload()"
      >
        <ul class="list" data-test="action-list" aria-label="Entity actions">
          <li v-for="a in items" :key="a.id">
            <button
              type="button"
              class="list-item"
              :class="{ active: a.id === selectedId, flagged: a.status === 'FAILED' }"
              :aria-current="a.id === selectedId ? 'true' : undefined"
              @click="selectedId = a.id"
            >
              <span class="d-flex align-items-center flex-wrap gap-2">
                <span class="pill" :class="actionStatusBadge[a.status]">{{ humanize(a.status) }}</span>
                <span v-if="a.human_steps.length && stepsDone(a) < a.human_steps.length" class="only-you">
                  Only you: {{ a.human_steps.length - stepsDone(a) }} step{{ a.human_steps.length - stepsDone(a) === 1 ? '' : 's' }}
                </span>
                <span class="ms-auto text-xs text-muted text-nowrap">{{ relativeTime(a.created_at) }}</span>
              </span>
              <span class="d-block list-item-title text-truncate mt-1">{{ kindLabel(a.kind) }}</span>
              <span class="d-block text-secondary text-truncate">{{ entityName(a.entity_id) }}</span>
              <span class="d-flex flex-wrap gap-3 text-xs text-muted mt-1 tabular">
                <span>Cost {{ formatMoney(a.cost_estimate) }}</span>
                <span>Yearly {{ formatMoney(a.annual_cost) }}</span>
                <span v-if="a.human_steps.length">Your steps {{ stepsDone(a) }}/{{ a.human_steps.length }}</span>
              </span>
            </button>
          </li>
        </ul>
      </StateBlock>
    </section>

    <section v-if="!selected" class="panel glass-panel" aria-label="Action detail">
      <div class="empty-state">
        <AppIcon name="entities" :size="24" class="empty-state-icon" />
        <p class="empty-state-title">Nothing selected</p>
        <p class="empty-state-text">Select an action in the queue to review it.</p>
      </div>
    </section>
    <section v-else class="panel glass-panel" data-test="action-detail" aria-labelledby="action-title">
      <div class="panel-header">
        <div class="min-w-0">
          <h2 id="action-title" class="panel-title">{{ kindLabel(selected.kind) }} &middot; {{ entityName(selected.entity_id) }}</h2>
          <div class="text-secondary small">{{ typeof selected.payload.summary === 'string' ? selected.payload.summary : '' }}</div>
        </div>
        <div class="panel-actions">
          <span class="pill" :class="actionStatusBadge[selected.status]">{{ humanize(selected.status) }}</span>
        </div>
      </div>

      <div class="panel-body">
        <div class="figures">
          <div>
            <div class="figure-label">One-time cost</div>
            <div class="figure-value">{{ formatMoney(selected.cost_estimate) }}</div>
          </div>
          <div>
            <div class="figure-label">Annual carrying cost</div>
            <div class="figure-value">{{ formatMoney(selected.annual_cost) }}</div>
          </div>
          <div class="small">
            <div><span class="text-secondary">Created</span> {{ formatDateTime(selected.created_at) }}</div>
            <div v-if="selected.opportunity_id">
              <RouterLink :to="`/entities/plan/${selected.opportunity_id}`">View the opportunity plan</RouterLink>
            </div>
            <div v-if="selected.ein_day"><span class="text-secondary">EIN day</span> {{ selected.ein_day }}</div>
          </div>
        </div>
        <div v-if="selected.cost_estimate === null && selected.status === 'PROPOSED'" class="small text-notice mt-2">
          No cost estimate for this state. Check the fees yourself before approving.
        </div>
      </div>

      <div class="panel-body small">
        <div v-if="selected.approved_by">Approved by <strong>{{ selected.approved_by }}</strong> {{ formatDateTime(selected.approved_at) }}</div>
        <div v-if="selected.rejected_by">Rejected by <strong>{{ selected.rejected_by }}</strong></div>
        <div v-if="selected.submitted_at">Submitted {{ formatDateTime(selected.submitted_at) }}<span v-if="selected.provider"> via {{ selected.provider }}</span><span v-if="selected.provider_ref" class="mono"> ({{ selected.provider_ref }})</span></div>
        <div v-if="selected.completed_at">Completed {{ formatDateTime(selected.completed_at) }}</div>
        <div v-if="selected.error" class="text-danger fw-medium">{{ selected.error }}</div>
        <div v-if="!selected.approved_by && !selected.rejected_by" class="text-secondary">Waiting for your decision. Nothing is filed until you approve.</div>
      </div>

      <div class="panel-body">
        <h3 class="section-label">Prepared</h3>
        <ActionPayload :payload="selected.payload" />
      </div>

      <div class="panel-body" data-test="human-steps">
        <div class="d-flex flex-wrap align-items-baseline gap-2 mb-2">
          <h3 class="section-label mb-0">Your steps</h3>
          <span class="ms-auto text-xs text-secondary">Only you can do these. Chimera never does them for you.</span>
        </div>
        <p v-if="!selected.human_steps.length" class="text-secondary small">No steps for you on this action.</p>
        <ol v-else class="steps">
          <li v-for="(step, i) in selected.human_steps" :key="step.id" class="step">
            <span class="step-num" :class="{ done: step.done_at }" :aria-label="step.done_at ? `Step ${i + 1}, done` : `Step ${i + 1}`">{{ step.done_at ? '✓' : i + 1 }}</span>
            <div class="small min-w-0">
              <div>{{ step.text }}</div>
              <div v-if="step.done_at" class="text-xs text-secondary mt-1">Confirmed by {{ step.done_by }} {{ formatDateTime(step.done_at) }}</div>
            </div>
            <div class="step-actions">
              <span class="only-you">Only you</span>
              <button
                v-if="!step.done_at"
                type="button"
                class="btn btn-sm btn-secondary"
                :disabled="!stepsOpen"
                :title="stepsOpen ? '' : 'Steps are confirmed after the action is approved and submitted'"
                @click="openStep(step)"
              >I did this</button>
              <span v-else class="pill tone-success">Done</span>
            </div>
          </li>
        </ol>
        <p v-if="selected.human_steps.length && !stepsOpen && selected.status === 'PROPOSED'" class="field-hint mt-2">
          You confirm these after you approve the action and it is submitted.
        </p>
      </div>

      <div v-if="selected.status === 'PROPOSED'" class="panel-footer">
        <button type="button" class="btn btn-primary" data-test="approve-action" @click="open('approve')">Approve&hellip;</button>
        <button type="button" class="btn btn-danger-quiet ms-auto" @click="open('reject')">Reject&hellip;</button>
      </div>
      <div v-else-if="selected.status === 'APPROVED'" class="panel-footer">
        <span class="text-secondary small">Approved; waiting for the worker to submit it.</span>
        <button type="button" class="btn btn-sm btn-danger-quiet ms-auto" @click="open('reject')">Reject&hellip;</button>
      </div>
    </section>
  </div>

  <NameConfirmDialog
    v-if="dialog?.kind === 'approve' && selected"
    :title="`Approve: ${kindLabel(selected.kind)}`"
    confirm-label="Approve"
    variant="success"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="approveBlocker"
    @close="dialog = null"
    @confirm="confirm"
  >
    <dl class="dl mb-3">
      <dt>Entity</dt><dd>{{ entityName(selected.entity_id) }}</dd>
      <dt>One-time cost</dt><dd class="tabular">{{ formatMoney(selected.cost_estimate) }}</dd>
      <dt>Annual carrying cost</dt><dd class="tabular">{{ formatMoney(selected.annual_cost) }}</dd>
    </dl>
    <p class="small text-secondary">
      Approving lets a worker prepare and submit it. Signing, paying state fees where you file yourself,
      and the other checklist steps stay with you.
    </p>
    <template v-if="needsName" #fields>
      <div class="mt-3">
        <label class="field-label required" for="aa-name">Legal name of the new entity</label>
        <input id="aa-name" v-model="legalName" class="input" :placeholder="entitiesById.get(selected.entity_id)?.legal_name ?? 'Acme Consulting LLC'" />
        <div class="field-hint">An LLC&rsquo;s name must end with LLC, L.L.C. or Limited Liability Company. Check that the state has it available.</div>
      </div>
    </template>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'reject' && selected"
    :title="`Reject: ${kindLabel(selected.kind)}?`"
    confirm-label="Reject"
    variant="danger"
    size="sm"
    :busy="decision.busy.value"
    :error="decision.error.value"
    @close="dialog = null"
    @confirm="confirm"
  >
    <p>
      Nothing is filed. <span v-if="selected.kind === 'FORM'">The proposed entity and its other open actions are cancelled too.</span>
    </p>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'step' && selected"
    title="Confirm you did this step"
    confirm-label="Confirm done"
    :busy="decision.busy.value"
    :error="decision.error.value"
    name-hint="Recorded as the person who did the step."
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="mb-2"><span class="only-you">Only you</span></p>
    <p class="mb-2">{{ dialog.step.text }}</p>
    <p class="small text-secondary">Confirm only once you have done it yourself. This is the only way a step is marked done.</p>
  </NameConfirmDialog>
</template>
