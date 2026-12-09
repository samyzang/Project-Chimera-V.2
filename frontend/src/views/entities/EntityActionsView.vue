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
  <div class="alert alert-info" role="note">
    <div class="alert-title">Some steps are yours alone</div>
    Chimera prepares filings and records your decisions. It never signs anything, never applies for an
    EIN as the responsible party, never makes a tax election, never completes bank identity checks
    (KYC), never acts as your SAM.gov entity administrator and never makes a size or socio-economic
    representation. Those steps appear in each action&rsquo;s checklist for you to do and confirm.
  </div>

  <div v-if="notice" class="alert alert-dismissible" :class="`alert-${notice.tone}`" role="status">
    {{ notice.text }}
    <button type="button" class="btn-close" aria-label="Dismiss" @click="notice = null"></button>
  </div>

  <div class="row g-3">
    <div class="col-lg-5">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Actions <span class="text-secondary fw-normal">({{ items.length }})</span></h3>
          <div class="card-actions d-flex gap-2">
            <select v-model="filter" class="form-select form-select-sm w-auto" aria-label="Status">
              <option value="open">Open</option>
              <option value="all">All</option>
              <option v-for="s in ENTITY_ACTION_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
            </select>
            <button type="button" class="btn btn-sm" :disabled="actions.loading.value" @click="actions.reload()">Refresh</button>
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
          <div class="list-group list-group-flush" data-test="action-list">
            <div
              v-for="a in items"
              :key="a.id"
              class="list-group-item queue-item"
              :class="{ active: a.id === selectedId }"
              role="button"
              tabindex="0"
              @click="selectedId = a.id"
              @keydown.enter="selectedId = a.id"
            >
              <div class="d-flex align-items-center gap-2">
                <span class="badge" :class="actionStatusBadge[a.status]">{{ humanize(a.status) }}</span>
                <strong class="text-truncate">{{ kindLabel(a.kind) }}</strong>
                <span class="ms-auto text-secondary small text-nowrap">{{ relativeTime(a.created_at) }}</span>
              </div>
              <div class="small mt-1 text-truncate">{{ entityName(a.entity_id) }}</div>
              <div class="small text-secondary d-flex gap-3">
                <span>Cost {{ formatMoney(a.cost_estimate) }}</span>
                <span>Yearly {{ formatMoney(a.annual_cost) }}</span>
                <span v-if="a.human_steps.length">Your steps {{ stepsDone(a) }}/{{ a.human_steps.length }}</span>
              </div>
            </div>
          </div>
        </StateBlock>
      </div>
    </div>

    <div class="col-lg-7">
      <div v-if="!selected" class="card"><div class="card-body text-secondary">Select an action to review it.</div></div>
      <div v-else class="card" data-test="action-detail">
        <div class="card-header">
          <div class="min-w-0">
            <h3 class="card-title">{{ kindLabel(selected.kind) }} &middot; {{ entityName(selected.entity_id) }}</h3>
            <div class="text-secondary small">{{ typeof selected.payload.summary === 'string' ? selected.payload.summary : '' }}</div>
          </div>
          <div class="card-actions">
            <span class="badge" :class="actionStatusBadge[selected.status]">{{ humanize(selected.status) }}</span>
          </div>
        </div>

        <div class="card-body border-bottom">
          <div class="row g-3">
            <div class="col-sm-4">
              <div class="text-secondary small">One-time cost</div>
              <div class="h3 mb-0">{{ formatMoney(selected.cost_estimate) }}</div>
            </div>
            <div class="col-sm-4">
              <div class="text-secondary small">Annual carrying cost</div>
              <div class="h3 mb-0">{{ formatMoney(selected.annual_cost) }}</div>
            </div>
            <div class="col-sm-4 small">
              <div><span class="text-secondary">Created</span> {{ formatDateTime(selected.created_at) }}</div>
              <div v-if="selected.opportunity_id">
                <RouterLink :to="`/entities/plan/${selected.opportunity_id}`">Opportunity plan</RouterLink>
              </div>
              <div v-if="selected.ein_day"><span class="text-secondary">EIN day</span> {{ selected.ein_day }}</div>
            </div>
          </div>
          <div v-if="selected.cost_estimate === null && selected.status === 'PROPOSED'" class="small text-orange mt-2">
            No cost estimate for this state. Check the fees yourself before approving.
          </div>
        </div>

        <div class="card-body border-bottom small">
          <div v-if="selected.approved_by">Approved by <strong>{{ selected.approved_by }}</strong> {{ formatDateTime(selected.approved_at) }}</div>
          <div v-if="selected.rejected_by">Rejected by <strong>{{ selected.rejected_by }}</strong></div>
          <div v-if="selected.submitted_at">Submitted {{ formatDateTime(selected.submitted_at) }}<span v-if="selected.provider"> via {{ selected.provider }}</span><span v-if="selected.provider_ref" class="mono"> ({{ selected.provider_ref }})</span></div>
          <div v-if="selected.completed_at">Completed {{ formatDateTime(selected.completed_at) }}</div>
          <div v-if="selected.error" class="text-red">{{ selected.error }}</div>
          <div v-if="!selected.approved_by && !selected.rejected_by" class="text-secondary">Waiting for your decision. Nothing is filed until you approve.</div>
        </div>

        <div class="card-body border-bottom">
          <h4 class="mb-2">Prepared</h4>
          <ActionPayload :payload="selected.payload" />
        </div>

        <div class="card-body border-bottom" data-test="human-steps">
          <div class="d-flex align-items-center mb-2">
            <h4 class="mb-0">Your steps</h4>
            <span class="ms-auto small text-secondary">Only you can do these. Chimera never does them for you.</span>
          </div>
          <div v-if="!selected.human_steps.length" class="text-secondary small">No steps for you on this action.</div>
          <div v-else class="list-group">
            <div v-for="(step, i) in selected.human_steps" :key="step.id" class="list-group-item py-2">
              <div class="d-flex gap-3 align-items-start">
                <span class="badge mt-1 flex-shrink-0" :class="step.done_at ? 'bg-green text-green-fg' : 'bg-secondary-lt'">{{ step.done_at ? 'Done' : i + 1 }}</span>
                <div class="flex-fill small">
                  <div>{{ step.text }}</div>
                  <div v-if="step.done_at" class="text-secondary">Confirmed by {{ step.done_by }} {{ formatDateTime(step.done_at) }}</div>
                </div>
                <span class="badge bg-azure-lt text-nowrap flex-shrink-0">Only you</span>
                <button
                  v-if="!step.done_at"
                  type="button"
                  class="btn btn-sm flex-shrink-0"
                  :disabled="!stepsOpen"
                  :title="stepsOpen ? '' : 'Steps are confirmed after the action is approved and submitted'"
                  @click="openStep(step)"
                >I did this</button>
              </div>
            </div>
          </div>
          <div v-if="selected.human_steps.length && !stepsOpen && selected.status === 'PROPOSED'" class="small text-secondary mt-2">
            You confirm these after you approve the action and it is submitted.
          </div>
        </div>

        <div v-if="selected.status === 'PROPOSED'" class="card-body d-flex gap-2">
          <button type="button" class="btn btn-success" data-test="approve-action" @click="open('approve')">Approve&hellip;</button>
          <button type="button" class="btn btn-outline-danger ms-auto" @click="open('reject')">Reject&hellip;</button>
        </div>
        <div v-else-if="selected.status === 'APPROVED'" class="card-body d-flex">
          <span class="text-secondary small">Approved; waiting for the worker to submit it.</span>
          <button type="button" class="btn btn-sm btn-outline-danger ms-auto" @click="open('reject')">Reject&hellip;</button>
        </div>
      </div>
    </div>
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
    <dl class="row small mb-2">
      <dt class="col-5">Entity</dt><dd class="col-7">{{ entityName(selected.entity_id) }}</dd>
      <dt class="col-5">One-time cost</dt><dd class="col-7">{{ formatMoney(selected.cost_estimate) }}</dd>
      <dt class="col-5">Annual carrying cost</dt><dd class="col-7">{{ formatMoney(selected.annual_cost) }}</dd>
    </dl>
    <p class="small text-secondary mb-0">
      Approving lets a worker prepare and submit it. Signing, paying state fees where you file yourself,
      and the other checklist steps stay with you.
    </p>
    <template v-if="needsName" #fields>
      <div class="mt-3">
        <label class="form-label required" for="aa-name">Legal name of the new entity</label>
        <input id="aa-name" v-model="legalName" class="form-control" :placeholder="entitiesById.get(selected.entity_id)?.legal_name ?? 'Acme Consulting LLC'" />
        <div class="form-hint">An LLC&rsquo;s name must end with LLC, L.L.C. or Limited Liability Company. Check that the state has it available.</div>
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
    <p class="mb-0">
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
    <p class="mb-1">{{ dialog.step.text }}</p>
    <p class="small text-secondary mb-0">Confirm only once you have done it yourself. This is the only way a step is marked done.</p>
  </NameConfirmDialog>
</template>
