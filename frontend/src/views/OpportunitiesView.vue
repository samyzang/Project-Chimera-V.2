<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { api } from '../api'
import type { EmploymentType, Opportunity, OpportunityStatus, Workload } from '../api/types'
import { EMPLOYMENT_TYPES, OPPORTUNITY_STATUSES } from '../api/types'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import WorkloadCreateForm from '../components/WorkloadCreateForm.vue'
import { fitScoreClass, formatDate, formatNumber, humanize, opportunityStatusBadge } from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'
import AppIcon from '../components/AppIcon.vue'

const router = useRouter()
const statusFilter = ref<OpportunityStatus | ''>('')
const typeFilter = ref<EmploymentType | ''>('')
const hideDiscarded = ref(true)

const opportunities = useAsync(() =>
  api.listOpportunities({
    status: statusFilter.value || undefined,
    employment_type: typeFilter.value || undefined,
    limit: 500,
  }),
)
const llcProfiles = useAsync(() => api.listLlcProfiles())
watch([statusFilter, typeFilter], () => void opportunities.reload())

const rows = computed<Opportunity[]>(() => {
  const list = [...(opportunities.data.value ?? [])]
  const visible = hideDiscarded.value && !statusFilter.value
    ? list.filter((o) => o.status !== 'DISCARDED')
    : list
  // Best fit first; unscored items (e.g. waiting for manual review) last.
  return visible.sort((a, b) => (b.fit_score ?? -1) - (a.fit_score ?? -1))
})
const discardedHidden = computed(() =>
  hideDiscarded.value && !statusFilter.value
    ? (opportunities.data.value ?? []).filter((o) => o.status === 'DISCARDED').length
    : 0,
)

function manualReviewReason(o: Opportunity): string {
  const d = o.compliance_decision
  const parts = [...(d?.flags ?? []), ...(d?.reasons ?? [])]
  if (d?.quarantined && !parts.length) parts.push('CUI markings found; quarantined, never sent to a model')
  return parts.join('; ') || 'Flagged for manual review by the compliance gate'
}

const SCORE_KEYS = [
  ['automatability', 'Automatability'],
  ['workflow_compatibility', 'Workflow fit'],
  ['financial_upside', 'Financial upside'],
  ['exclusivity_conflict_risk', 'Exclusivity risk'],
] as const

function scoreParts(o: Opportunity): { label: string; value: string }[] {
  const b = o.score_breakdown ?? {}
  return SCORE_KEYS.filter(([k]) => typeof b[k] === 'number').map(([k, label]) => ({
    label,
    value: formatNumber(b[k] as number, 0),
  }))
}

const expanded = ref<string | null>(null)
const rowAction = useAction()
const sourcing = useAction()
const sourcingQueued = ref(false)

async function setStatus(o: Opportunity, status: OpportunityStatus): Promise<void> {
  await rowAction.run(async () => {
    await api.setOpportunityStatus(o.id, status)
    await opportunities.reload()
  })
}

async function runSourcing(): Promise<void> {
  sourcingQueued.value = false
  sourcingQueued.value = await sourcing.run(() => api.runSourcing())
}

const converting = ref<Opportunity | null>(null)
const converted = ref<Workload | null>(null)
async function onConverted(w: Workload): Promise<void> {
  converting.value = null
  converted.value = w
  await opportunities.reload()
}
</script>

<template>
  <header class="page-head">
    <div class="page-head-text">
      <h1 class="page-title">Opportunities</h1>
      <p class="page-lede">Sourced from permitted sources only, best fit first.</p>
    </div>
    <div class="page-tools">
      <div>
        <label class="field-label" for="opp-status">Status</label>
        <select id="opp-status" v-model="statusFilter" class="select input-sm w-auto">
          <option value="">Any status</option>
          <option v-for="s in OPPORTUNITY_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
      </div>
      <div>
        <label class="field-label" for="opp-type">Employment type</label>
        <select id="opp-type" v-model="typeFilter" class="select input-sm w-auto">
          <option value="">Any type</option>
          <option v-for="t in EMPLOYMENT_TYPES" :key="t" :value="t">{{ t }}</option>
        </select>
      </div>
      <label v-if="!statusFilter" class="check switch mb-0 small tool-check">
        <input v-model="hideDiscarded" type="checkbox" class="check-input" />
        <span class="check-label">Hide discarded</span>
      </label>
      <button type="button" class="btn btn-sm btn-primary" :disabled="sourcing.busy.value" @click="runSourcing">
        <span v-if="sourcing.busy.value" class="spinner" aria-hidden="true"></span>
        Run sourcing now
      </button>
    </div>
  </header>

  <div v-if="sourcingQueued" class="notice tone-info" role="status">
    <AppIcon name="info" class="notice-icon" />
    <div class="notice-content">
      Sourcing run queued. New opportunities appear after the worker finishes; refresh to see them.
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="sourcingQueued = false"><AppIcon name="close" :size="16" /></button>
  </div>
  <div v-if="sourcing.error.value" class="notice tone-danger" role="alert">
    <AppIcon name="alert" class="notice-icon" />
    <div class="notice-content">
      Could not queue sourcing: {{ sourcing.error.value }}
    </div>
  </div>
  <div v-if="converted" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      Created workload <strong>{{ converted.company }} &middot; {{ converted.role }}</strong>
      with AI policy {{ humanize(converted.ai_use_policy) }}.
      <a href="#" @click.prevent="router.push('/workloads')">Open workloads</a>
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="converted = null"><AppIcon name="close" :size="16" /></button>
  </div>
  <div v-if="rowAction.error.value" class="notice tone-danger" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ rowAction.error.value }}</div></div>

  <div class="panel glass-panel">
    <StateBlock
      :loading="opportunities.loading.value && !opportunities.data.value"
      :error="opportunities.error.value"
      :empty="rows.length === 0"
      empty-title="No opportunities"
      empty-text="Run sourcing to pull from the configured, permitted sources."
      @retry="opportunities.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th class="w-1">Fit</th>
              <th>Opportunity</th>
              <th>Type</th>
              <th>Status</th>
              <th>Deadline</th>
              <th>Source</th>
              <th class="w-1"></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="o in rows" :key="o.id">
              <tr>
                <td>
                  <span class="fit-score" :class="fitScoreClass(o.fit_score)">
                    {{ o.fit_score === null ? '—' : Math.round(o.fit_score) }}
                  </span>
                </td>
                <td class="min-w-0">
                  <div class="d-flex align-items-center gap-2">
                    <a v-if="o.url" :href="o.url" target="_blank" rel="noopener noreferrer" class="fw-semibold">{{ o.title }}</a>
                    <span v-else class="fw-semibold">{{ o.title }}</span>
                    <span v-if="o.manual_review" class="pill tone-notice" :title="manualReviewReason(o)">Manual review</span>
                  </div>
                  <div class="text-secondary small">
                    {{ o.organization ?? 'Unknown organization' }}<span v-if="o.location"> &middot; {{ o.location }}</span>
                    <span v-if="o.language !== 'en'"> &middot; {{ o.language }}</span>
                  </div>
                  <div v-if="o.manual_review" class="small text-notice mt-1">{{ manualReviewReason(o) }}</div>
                  <div v-if="o.status === 'DISCARDED' && o.discard_reason" class="small text-secondary mt-1">
                    Discarded: {{ o.discard_reason }}
                  </div>
                </td>
                <td><span class="pill tone-neutral">{{ o.employment_type }}</span></td>
                <td><span class="pill" :class="opportunityStatusBadge[o.status]">{{ humanize(o.status) }}</span></td>
                <td class="text-nowrap">{{ formatDate(o.response_deadline) }}</td>
                <td class="text-secondary small">{{ o.source }}</td>
                <td class="text-nowrap">
                  <div class="btn-group flex-nowrap justify-content-end">
                    <button
                      v-if="o.status === 'NEW'"
                      type="button"
                      class="btn btn-sm btn-secondary"
                      :disabled="rowAction.busy.value"
                      @click="setStatus(o, 'SHORTLISTED')"
                    >Shortlist</button>
                    <button
                      v-if="o.status !== 'CONVERTED'"
                      type="button"
                      class="btn btn-sm btn-primary"
                      :disabled="rowAction.busy.value"
                      @click="converting = o"
                    >Convert</button>
                    <button
                      v-if="o.status !== 'DISCARDED' && o.status !== 'CONVERTED'"
                      type="button"
                      class="btn btn-sm btn-danger-quiet"
                      :disabled="rowAction.busy.value"
                      @click="setStatus(o, 'DISCARDED')"
                    >Discard</button>
                    <RouterLink
                      v-if="o.status !== 'DISCARDED'"
                      :to="`/entities/plan/${o.id}`"
                      class="btn btn-sm btn-quiet"
                      title="Which entity this opportunity should use, and what it costs"
                    >Entity plan</RouterLink>
                    <button
                      type="button"
                      class="btn btn-sm btn-quiet"
                      :aria-expanded="expanded === o.id"
                      @click="expanded = expanded === o.id ? null : o.id"
                    >{{ expanded === o.id ? 'Less' : 'More' }}</button>
                  </div>
                </td>
              </tr>
              <tr v-if="expanded === o.id">
                <td></td>
                <td colspan="6" class="sheet-sunken small">
                  <div class="row g-3">
                    <div class="col-md-5">
                      <div class="fw-semibold mb-1">Score breakdown</div>
                      <div v-if="!scoreParts(o).length" class="text-secondary">Not scored.</div>
                      <div v-for="p in scoreParts(o)" :key="p.label" class="d-flex">
                        <span class="text-secondary">{{ p.label }}</span><span class="ms-auto">{{ p.value }}</span>
                      </div>
                    </div>
                    <div class="col-md-7">
                      <div class="fw-semibold mb-1">Compliance gate</div>
                      <div v-if="!o.compliance_decision" class="text-secondary">Not a GovCon solicitation; gate not applied.</div>
                      <template v-else>
                        <div>Eligible: {{ o.compliance_decision.eligible ? 'yes' : 'no' }}</div>
                        <div v-for="r in o.compliance_decision.reasons ?? []" :key="r" class="text-danger">{{ r }}</div>
                        <div v-for="f in o.compliance_decision.flags ?? []" :key="f" class="text-notice">{{ f }}</div>
                      </template>
                    </div>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <div v-if="discardedHidden" class="panel-footer text-secondary small">
        {{ discardedHidden }} discarded hidden.
      </div>
    </StateBlock>
  </div>

  <ModalDialog v-if="converting" title="Convert to a workload" size="lg" @close="converting = null">
    <p class="text-secondary small">
      Creates an engagement from <strong>{{ converting.title }}</strong> and marks the opportunity converted.
    </p>
    <WorkloadCreateForm
      :initial="{
        company: converting.organization ?? '',
        role: converting.title,
        employment_type: converting.employment_type,
        opportunity_id: converting.id,
        status: 'APPLYING',
      }"
      :llc-profiles="llcProfiles.data.value ?? []"
      submit-label="Create workload"
      @created="onConverted"
      @cancel="converting = null"
    />
  </ModalDialog>
</template>
