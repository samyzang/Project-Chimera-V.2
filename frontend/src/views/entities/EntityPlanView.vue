<script setup lang="ts">
// Which entity an opportunity should use (GET /entities/plan/{id}), and the
// button that records the plan's actions as PROPOSED for approval.
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '../../api'
import type { PlanRequest, ProposedPlan } from '../../api/types'
import { BUSINESS_REASONS } from '../../api/types'
import StateBlock from '../../components/StateBlock.vue'
import { formatDate, humanize, kindLabel, planDecisionBadge } from '../../lib/format'
import { formatMoney } from '../../lib/money'
import { useEntities } from '../../lib/register'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const route = useRoute()
const router = useRouter()
const opportunityId = computed(() =>
  typeof route.params.opportunityId === 'string' && route.params.opportunityId ? route.params.opportunityId : null,
)

const opportunities = useAsync(() => api.listOpportunities({ limit: 500 }))
const { entityName, existing } = useEntities()
const choices = computed(() => (opportunities.data.value ?? []).filter((o) => o.status !== 'DISCARDED'))
const opportunity = computed(() => (opportunities.data.value ?? []).find((o) => o.id === opportunityId.value) ?? null)

function choose(id: string): void {
  void router.push(id ? `/entities/plan/${id}` : '/entities/plan')
}

// Optional inputs to the plan; applied with "Re-plan".
const inputs = reactive({ reason: '', reason_text: '', dba_name: '', entity_id: '' })
const applied = ref<PlanRequest>({})
function request(): PlanRequest {
  return {
    reason: inputs.reason || null,
    reason_text: inputs.reason_text.trim() || null,
    dba_name: inputs.dba_name.trim() || null,
    entity_id: inputs.entity_id || null,
  }
}

const plan = useAsync(
  () => (opportunityId.value ? api.viewPlan(opportunityId.value, applied.value) : Promise.resolve(null)),
)
watch(opportunityId, () => {
  Object.assign(inputs, { reason: '', reason_text: '', dba_name: '', entity_id: '' })
  applied.value = {}
  proposed.value = null
  plan.data.value = null
  void plan.reload()
})

function replan(): void {
  applied.value = request()
  proposed.value = null
  void plan.reload()
}

const propose = useAction()
const proposed = ref<ProposedPlan | null>(null)
async function proposePlan(): Promise<void> {
  if (!opportunityId.value) return
  let result: ProposedPlan | null = null
  const ok = await propose.run(async () => {
    result = await api.proposePlan(opportunityId.value as string, applied.value)
  })
  if (ok && result) {
    proposed.value = result
    plan.data.value = (result as ProposedPlan).plan
  }
}
const canPropose = computed(() => {
  const d = plan.data.value?.decision
  return d !== undefined && d !== 'BLOCKED' && d !== 'NO_ENTITY_NEEDED' && (plan.data.value?.actions.length ?? 0) > 0
})
</script>

<template>
  <div class="panel glass-panel mb-3">
    <div class="panel-body d-flex flex-wrap align-items-end gap-3">
      <div class="flex-fill" style="min-width: 18rem">
        <label class="field-label" for="plan-opp">Opportunity</label>
        <select id="plan-opp" class="select" :value="opportunityId ?? ''" @change="choose(($event.target as HTMLSelectElement).value)">
          <option value="">Choose an opportunity</option>
          <option v-for="o in choices" :key="o.id" :value="o.id">{{ o.title }} &middot; {{ o.organization ?? 'Unknown' }} ({{ o.employment_type }})</option>
        </select>
      </div>
      <div v-if="opportunity" class="small text-secondary">
        {{ humanize(opportunity.status) }}<span v-if="opportunity.location"> &middot; {{ opportunity.location }}</span>
        <span v-if="opportunity.response_deadline"> &middot; due {{ formatDate(opportunity.response_deadline) }}</span>
      </div>
    </div>
  </div>

  <div v-if="!opportunityId" class="panel glass-panel">
    <StateBlock :loading="opportunities.loading.value && !opportunities.data.value" :error="opportunities.error.value" :empty="true" empty-title="Choose an opportunity" empty-text="The plan says whether it needs an entity, which one to use, and what that costs. Planning is read-only until you propose it." @retry="opportunities.reload()" />
  </div>

  <div v-else class="row g-3">
    <div class="col-lg-8">
      <div class="panel glass-panel">
        <StateBlock :loading="plan.loading.value && !plan.data.value" :error="plan.error.value" @retry="plan.reload()">
          <template v-if="plan.data.value">
            <div class="panel-header">
              <div>
                <h3 class="panel-title d-flex align-items-center gap-2">
                  <span class="pill" :class="planDecisionBadge[plan.data.value.decision]">{{ kindLabel(plan.data.value.decision) }}</span>
                  <span>{{ plan.data.value.entity_name ?? (plan.data.value.decision === 'NEW_ENTITY' ? 'A new entity' : 'No entity') }}</span>
                </h3>
                <div v-if="plan.data.value.recommendation" class="small mt-1">{{ plan.data.value.recommendation }}</div>
              </div>
            </div>
            <div class="panel-body">
              <div class="row g-3">
                <div class="col-sm-3">
                  <div class="text-secondary small">One-time cost</div>
                  <div class="figure-value">{{ formatMoney(plan.data.value.cost_estimate) }}</div>
                </div>
                <div class="col-sm-3">
                  <div class="text-secondary small">Annual carrying cost</div>
                  <div class="figure-value">{{ formatMoney(plan.data.value.annual_carrying_cost) }}</div>
                </div>
                <div class="col-sm-3">
                  <div class="text-secondary small">Timeline</div>
                  <div class="figure-value">{{ plan.data.value.timeline_days === null ? '—' : `${plan.data.value.timeline_days} days` }}</div>
                </div>
                <div class="col-sm-3">
                  <div class="text-secondary small">SAM lead time</div>
                  <div class="figure-value">
                    <span v-if="plan.data.value.sam_lead_time_ok === null" class="text-secondary">n/a</span>
                    <span v-else-if="plan.data.value.sam_lead_time_ok" class="text-success">fits</span>
                    <span v-else class="text-danger">too short</span>
                  </div>
                </div>
              </div>
              <div v-if="plan.data.value.business_reason" class="small mt-2">
                Reason for a new entity: <strong>{{ humanize(plan.data.value.business_reason) }}</strong>
                <span v-if="plan.data.value.reason_text"> &middot; {{ plan.data.value.reason_text }}</span>
              </div>
            </div>
            <div v-if="plan.data.value.warnings.length" class="panel-body tone-warning small">
              <div v-for="w in plan.data.value.warnings" :key="w">{{ w }}</div>
            </div>
            <div class="panel-body small">
              <div class="fw-semibold mb-1">Why</div>
              <ul class="mb-0 ps-3">
                <li v-for="r in plan.data.value.reasons" :key="r">{{ r }}</li>
                <li v-if="!plan.data.value.reasons.length" class="text-secondary">No reasons given.</li>
              </ul>
              <template v-if="plan.data.value.assumptions.length">
                <div class="fw-semibold mt-3 mb-1">Assumptions</div>
                <ul class="mb-0 ps-3 text-secondary">
                  <li v-for="a in plan.data.value.assumptions" :key="a">{{ a }}</li>
                </ul>
              </template>
            </div>
            <div class="panel-sheet table-scroll">
              <table class="data-table">
                <thead>
                  <tr><th>Step</th><th>Entity</th><th>Cost</th><th>Yearly</th><th></th></tr>
                </thead>
                <tbody>
                  <tr v-for="(a, i) in plan.data.value.actions" :key="i">
                    <td>
                      <div class="fw-semibold">{{ kindLabel(a.kind) }}<span v-if="a.state"> &middot; {{ a.state }}</span></div>
                      <div class="small text-secondary">{{ a.summary }}</div>
                    </td>
                    <td class="small">{{ a.entity_id ? entityName(a.entity_id) : 'the new entity' }}</td>
                    <td class="text-nowrap">{{ formatMoney(a.cost_estimate) }}</td>
                    <td class="text-nowrap">{{ formatMoney(a.annual_cost) }}</td>
                    <td><span v-if="a.follow_on" class="pill tone-neutral" title="Opened automatically once the previous step completes">later</span></td>
                  </tr>
                  <tr v-if="!plan.data.value.actions.length">
                    <td colspan="5" class="text-secondary small">
                      {{ plan.data.value.decision === 'BLOCKED' ? 'Nothing can be planned until the reasons above are resolved.' : 'No entity action is needed.' }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="panel-footer d-flex flex-wrap align-items-center gap-2">
              <span class="small text-secondary">
                Proposing records these actions as proposed. Each one still needs your approval in the action queue.
              </span>
              <button type="button" class="btn btn-primary ms-auto" :disabled="!canPropose || propose.busy.value || proposed !== null" data-test="propose-plan" @click="proposePlan">
                Propose this plan
              </button>
            </div>
            <div v-if="propose.error.value" class="notice tone-danger m-3" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ propose.error.value }}</div></div>
            <div v-if="proposed" class="notice tone-success m-3" role="status">
              <AppIcon name="check" class="notice-icon" />
              <div class="notice-content">
                <template v-if="proposed.actions.length">
                  {{ proposed.actions.length }} action{{ proposed.actions.length === 1 ? '' : 's' }} proposed.
                  <RouterLink :to="{ path: '/entities/actions', query: { id: proposed.actions[0]?.id } }">Review in the action queue</RouterLink>
                </template>
                <template v-else>Nothing new to propose: these actions are already open.</template>
              </div>
            </div>
          </template>
        </StateBlock>
      </div>
    </div>

    <div class="col-lg-4">
      <form class="panel glass-panel" @submit.prevent="replan">
        <div class="panel-header"><h3 class="panel-title">Plan inputs</h3></div>
        <div class="panel-body">
          <p class="small text-secondary">
            The default is to reuse an entity in good standing. A new entity needs an allowed business
            reason; anything else is blocked. A new entity inherits no certification, set-aside, past
            performance or clearance.
          </p>
          <div class="mb-2">
            <label class="field-label" for="pi-entity">Prefer entity</label>
            <select id="pi-entity" v-model="inputs.entity_id" class="select input-sm">
              <option value="">Let the planner choose</option>
              <option v-for="e in existing" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
            </select>
          </div>
          <div class="mb-2">
            <label class="field-label" for="pi-dba">Assumed name (DBA)</label>
            <input id="pi-dba" v-model="inputs.dba_name" class="input input-sm" />
          </div>
          <div class="mb-2">
            <label class="field-label" for="pi-reason">New-entity reason</label>
            <select id="pi-reason" v-model="inputs.reason" class="select input-sm">
              <option value="">None</option>
              <option v-for="r in BUSINESS_REASONS" :key="r" :value="r">{{ humanize(r) }}</option>
            </select>
          </div>
          <div>
            <label class="field-label" for="pi-text">Reason in your words</label>
            <textarea id="pi-text" v-model="inputs.reason_text" class="input input-sm" rows="2" maxlength="2000"></textarea>
          </div>
        </div>
        <div class="panel-footer text-end">
          <button type="submit" class="btn btn-sm" :disabled="plan.loading.value">Re-plan</button>
        </div>
      </form>
    </div>
  </div>
</template>
