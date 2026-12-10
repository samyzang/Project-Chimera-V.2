<script setup lang="ts">
// Edit an engagement. Both tabs start from GET /workloads/{id}, which returns
// every operating and policy field. Operating details go to PATCH
// /workloads/{id}; policy fields change only through PATCH /workloads/{id}/policy.
// Company, role, employment type and LLC profile cannot be changed through the
// API, so they are read-only. Only fields that differ from the loaded values are sent.
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../api'
import type { Workload, WorkloadDetail, WorkloadPolicy, WorkloadPolicyUpdate, WorkloadUpdate } from '../api/types'
import { AI_USE_POLICIES, DATA_CLASSES, PAY_BASES, WORKLOAD_STATUSES } from '../api/types'
import { humanize } from '../lib/format'
import { formatMoney, moneyInputProblem, normalizeMoneyInput, toCents } from '../lib/money'
import { useAction, useAsync } from '../lib/useAsync'

const props = defineProps<{ workload: Workload; llcName: string | null }>()
const emit = defineEmits<{ saved: []; cancel: [] }>()

const tab = ref<'details' | 'policy'>('details')
const current = useAsync(() => api.getWorkload(props.workload.id))

// --- operating details --------------------------------------------------------
const DECIMALS = [
  'compensation_amount',
  'retirement_deferral_ytd',
  'subcontract_paid_total',
  'subcontract_paid_to_others',
] as const
type DecimalKey = (typeof DECIMALS)[number]

const details = reactive({
  status: props.workload.status,
  timezone: props.workload.timezone,
  expected_weekly_hours: '' as number | '',
  competitors: '',
  compensation_amount: '',
  retirement_deferral_ytd: '',
  retirement_deferral_year: '' as number | '',
  subcontract_paid_total: '',
  subcontract_paid_to_others: '',
})

function fillDetails(w: WorkloadDetail): void {
  details.status = w.status
  details.timezone = w.timezone
  details.expected_weekly_hours = w.expected_weekly_hours ?? ''
  details.competitors = w.competitors.join(', ')
  for (const key of DECIMALS) details[key] = w[key] ?? ''
  details.retirement_deferral_year = w.retirement_deferral_year ?? ''
}
watch(current.data, (w) => w && fillDetails(w), { immediate: true })

const detailsAction = useAction()
const detailsSaved = ref(false)

function sameDecimal(a: string, b: string | null): boolean {
  if (!a.trim() || b === null) return !a.trim() && b === null
  return toCents(normalizeMoneyInput(a)) === toCents(b)
}

const decimalProblems = computed(() => {
  const problems: Partial<Record<DecimalKey, string>> = {}
  for (const key of DECIMALS) {
    const value = details[key].trim()
    if (!value) continue
    const problem = moneyInputProblem(value, { allowZero: true })
    if (problem) problems[key] = problem
  }
  return problems
})

function detailsPayload(): WorkloadUpdate {
  const w = current.data.value
  if (!w) return {}
  const body: WorkloadUpdate = {}
  if (details.status !== w.status) body.status = details.status
  if (details.timezone.trim() && details.timezone.trim() !== w.timezone) body.timezone = details.timezone.trim()
  const hours = details.expected_weekly_hours === '' ? null : details.expected_weekly_hours
  if (hours !== w.expected_weekly_hours) body.expected_weekly_hours = hours
  const competitors = details.competitors.split(',').map((c) => c.trim()).filter(Boolean)
  if (competitors.join('\n') !== w.competitors.join('\n')) body.competitors = competitors
  for (const key of DECIMALS) {
    if (sameDecimal(details[key], w[key])) continue
    const value = details[key].trim()
    // The deferral total is never null in the database; blank means zero.
    if (!value) body[key] = key === 'retirement_deferral_ytd' ? '0' : null
    else body[key] = normalizeMoneyInput(value)
  }
  const year = details.retirement_deferral_year === '' ? null : details.retirement_deferral_year
  if (year !== w.retirement_deferral_year) body.retirement_deferral_year = year
  return body
}
const detailsChanged = computed(() => Object.keys(detailsPayload()).length > 0)
const detailsValid = computed(() => Object.keys(decimalProblems.value).length === 0)

async function saveDetails(): Promise<void> {
  detailsSaved.value = false
  let updated: WorkloadDetail | null = null
  const ok = await detailsAction.run(async () => {
    updated = await api.updateWorkload(props.workload.id, detailsPayload())
  })
  if (ok && updated) {
    current.data.value = updated
    detailsSaved.value = true
    emit('saved')
  }
}

// --- policy ------------------------------------------------------------------
type PolicyForm = Omit<WorkloadPolicy, 'id' | 'employment_type' | 'approved_ai_tools'> & { approved_ai_tools: string }
const policyForm = ref<PolicyForm | null>(null)
const policyAction = useAction()
const policySaved = ref(false)

function startPolicyEdit(): void {
  const p = current.data.value
  if (!p) return
  policyForm.value = {
    data_class: p.data_class,
    pay_basis: p.pay_basis,
    government_funded: p.government_funded,
    exclusivity_clause: p.exclusivity_clause,
    disclosure_required: p.disclosure_required,
    ai_use_policy: p.ai_use_policy,
    allow_cloud_llm: p.allow_cloud_llm,
    jurisdiction: p.jurisdiction,
    approved_ai_tools: p.approved_ai_tools.join(', '),
  }
}

function policyPayload(): WorkloadPolicyUpdate {
  const p = current.data.value
  const f = policyForm.value
  if (!p || !f) return {}
  const body: WorkloadPolicyUpdate = {}
  const tools = f.approved_ai_tools.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean).sort()
  if (tools.join(',') !== [...p.approved_ai_tools].sort().join(',')) body.approved_ai_tools = tools
  const keys = [
    'data_class',
    'pay_basis',
    'ai_use_policy',
    'government_funded',
    'exclusivity_clause',
    'disclosure_required',
    'allow_cloud_llm',
  ] as const
  for (const key of keys) {
    if (f[key] !== p[key]) Object.assign(body, { [key]: f[key] })
  }
  const jurisdiction = f.jurisdiction.trim().toUpperCase()
  if (jurisdiction !== p.jurisdiction) body.jurisdiction = jurisdiction
  return body
}
const policyChanged = computed(() => Object.keys(policyPayload()).length > 0)

async function savePolicy(): Promise<void> {
  policySaved.value = false
  const ok = await policyAction.run(() => api.updatePolicy(props.workload.id, policyPayload()))
  if (ok) {
    await current.reload()
    policyForm.value = null
    policySaved.value = true
    emit('saved')
  }
}
</script>

<template>
  <dl class="row small mb-3">
    <dt class="col-sm-3">Company</dt><dd class="col-sm-9">{{ workload.company }}</dd>
    <dt class="col-sm-3">Role</dt><dd class="col-sm-9">{{ workload.role }}</dd>
    <dt class="col-sm-3">Employment type</dt><dd class="col-sm-9">{{ workload.employment_type }}</dd>
    <dt class="col-sm-3">LLC profile</dt><dd class="col-sm-9">{{ llcName ?? 'None' }}</dd>
    <template v-if="current.data.value?.compensation_amount">
      <dt class="col-sm-3">Compensation</dt>
      <dd class="col-sm-9">
        {{ current.data.value.currency === 'USD' ? formatMoney(current.data.value.compensation_amount) : `${current.data.value.compensation_amount} ${current.data.value.currency}` }}
        <span v-if="current.data.value.compensation_unit" class="text-secondary">per {{ current.data.value.compensation_unit }}</span>
      </dd>
    </template>
  </dl>
  <p class="text-secondary small">These identify the engagement and cannot be changed here.</p>

  <ul class="nav nav-tabs mb-3">
    <li class="nav-item">
      <a href="#" class="nav-link" :class="{ active: tab === 'details' }" @click.prevent="tab = 'details'">Operating details</a>
    </li>
    <li class="nav-item">
      <a href="#" class="nav-link" :class="{ active: tab === 'policy' }" @click.prevent="tab = 'policy'">Policy profile</a>
    </li>
  </ul>

  <div v-if="current.error.value" class="alert alert-danger" role="alert">
    <div class="d-flex align-items-start gap-3">
      <div class="flex-fill">Could not load this workload: {{ current.error.value }}</div>
      <button type="button" class="btn btn-sm" @click="current.reload()">Retry</button>
    </div>
  </div>
  <div v-else-if="!current.data.value" class="d-flex align-items-center gap-2 py-3 text-secondary">
    <span class="spinner-border spinner-border-sm" aria-hidden="true"></span> Loading the workload&hellip;
  </div>

  <form v-else-if="tab === 'details'" @submit.prevent="saveDetails">
    <div class="row g-3">
      <div class="col-md-4">
        <label class="form-label" for="we-status">Status</label>
        <select id="we-status" v-model="details.status" class="form-select">
          <option v-for="s in WORKLOAD_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-tz">Timezone</label>
        <input id="we-tz" v-model="details.timezone" class="form-control" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-hours">Hours / week</label>
        <input id="we-hours" v-model.number="details.expected_weekly_hours" type="number" min="0" max="168" class="form-control" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-comp">Compensation amount</label>
        <input id="we-comp" v-model="details.compensation_amount" class="form-control" :class="{ 'is-invalid': decimalProblems.compensation_amount }" inputmode="decimal" />
        <div class="invalid-feedback">{{ decimalProblems.compensation_amount }}</div>
      </div>
      <div class="col-md-8">
        <label class="form-label" for="we-competitors">Competitors</label>
        <input id="we-competitors" v-model="details.competitors" class="form-control" placeholder="Comma-separated" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-def">401(k) deferral YTD</label>
        <input id="we-def" v-model="details.retirement_deferral_ytd" class="form-control" :class="{ 'is-invalid': decimalProblems.retirement_deferral_ytd }" inputmode="decimal" />
        <div class="invalid-feedback">{{ decimalProblems.retirement_deferral_ytd }}</div>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-defy">Deferral year</label>
        <input id="we-defy" v-model.number="details.retirement_deferral_year" type="number" min="2000" max="2100" class="form-control" />
      </div>
      <div class="col-md-4"></div>
      <div class="col-md-4">
        <label class="form-label" for="we-subt">Subcontract: paid total</label>
        <input id="we-subt" v-model="details.subcontract_paid_total" class="form-control" :class="{ 'is-invalid': decimalProblems.subcontract_paid_total }" inputmode="decimal" />
        <div class="invalid-feedback">{{ decimalProblems.subcontract_paid_total }}</div>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-subo">Subcontract: paid to others</label>
        <input id="we-subo" v-model="details.subcontract_paid_to_others" class="form-control" :class="{ 'is-invalid': decimalProblems.subcontract_paid_to_others }" inputmode="decimal" />
        <div class="invalid-feedback">{{ decimalProblems.subcontract_paid_to_others }}</div>
      </div>
    </div>
    <p class="text-secondary small mt-3 mb-0">
      Fields show the saved values. Only the fields you change are sent; clear a field to remove its value.
    </p>
    <div v-if="detailsAction.error.value" class="alert alert-danger mt-3 mb-0">{{ detailsAction.error.value }}</div>
    <div v-if="detailsSaved" class="alert alert-success mt-3 mb-0">Saved.</div>
    <div class="d-flex justify-content-end gap-2 mt-3">
      <button type="button" class="btn" @click="emit('cancel')">Close</button>
      <button type="submit" class="btn btn-primary" :disabled="!detailsChanged || !detailsValid || detailsAction.busy.value">Save details</button>
    </div>
  </form>

  <div v-else>
    <template v-if="!policyForm">
      <dl class="row small mb-0">
        <dt class="col-sm-4">AI-use policy</dt><dd class="col-sm-8">{{ humanize(current.data.value.ai_use_policy) }}</dd>
        <dt class="col-sm-4">Approved AI tools</dt><dd class="col-sm-8">{{ current.data.value.approved_ai_tools.join(', ') || '—' }}</dd>
        <dt class="col-sm-4">Cloud models allowed</dt><dd class="col-sm-8">{{ current.data.value.allow_cloud_llm ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Data class</dt><dd class="col-sm-8">{{ current.data.value.data_class }}</dd>
        <dt class="col-sm-4">Pay basis</dt><dd class="col-sm-8">{{ humanize(current.data.value.pay_basis) }}</dd>
        <dt class="col-sm-4">Government funded</dt><dd class="col-sm-8">{{ current.data.value.government_funded ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Exclusivity clause</dt><dd class="col-sm-8">{{ current.data.value.exclusivity_clause ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">AI disclosure required</dt><dd class="col-sm-8">{{ current.data.value.disclosure_required ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Jurisdiction</dt><dd class="col-sm-8">{{ current.data.value.jurisdiction }}</dd>
      </dl>
      <div v-if="policySaved" class="alert alert-success mt-3 mb-0">Policy saved.</div>
      <div class="d-flex justify-content-end gap-2 mt-3">
        <button type="button" class="btn" @click="emit('cancel')">Close</button>
        <button type="button" class="btn btn-primary" @click="startPolicyEdit">Change policy</button>
      </div>
    </template>
    <form v-else @submit.prevent="savePolicy">
      <p class="text-secondary small">
        Set this from what the contract says. Database rules still apply: CUI is never sent to a
        cloud model, and GovCon data is FCI or CUI.
      </p>
      <div class="row g-3">
        <div class="col-md-4">
          <label class="form-label" for="wp-ai">AI-use policy</label>
          <select id="wp-ai" v-model="policyForm.ai_use_policy" class="form-select">
            <option v-for="p in AI_USE_POLICIES" :key="p" :value="p">{{ humanize(p) }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-dc">Data class</label>
          <select id="wp-dc" v-model="policyForm.data_class" class="form-select">
            <option v-for="d in DATA_CLASSES" :key="d" :value="d">{{ d }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-pay">Pay basis</label>
          <select id="wp-pay" v-model="policyForm.pay_basis" class="form-select">
            <option v-for="p in PAY_BASES" :key="p" :value="p">{{ humanize(p) }}</option>
          </select>
        </div>
        <div class="col-md-8">
          <label class="form-label" for="wp-tools">Approved AI tools</label>
          <input id="wp-tools" v-model="policyForm.approved_ai_tools" class="form-control" placeholder="Comma-separated" />
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-jur">Jurisdiction</label>
          <input id="wp-jur" v-model="policyForm.jurisdiction" class="form-control" />
        </div>
        <div class="col-12 d-flex flex-wrap gap-4">
          <label class="form-check mb-0"><input v-model="policyForm.government_funded" type="checkbox" class="form-check-input" /><span class="form-check-label">Government funded</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.exclusivity_clause" type="checkbox" class="form-check-input" /><span class="form-check-label">Exclusivity clause</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.disclosure_required" type="checkbox" class="form-check-input" /><span class="form-check-label">AI disclosure required</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.allow_cloud_llm" type="checkbox" class="form-check-input" /><span class="form-check-label">Cloud models allowed</span></label>
        </div>
      </div>
      <div v-if="policyAction.error.value" class="alert alert-danger mt-3 mb-0">{{ policyAction.error.value }}</div>
      <div class="d-flex justify-content-end gap-2 mt-3">
        <button type="button" class="btn" @click="policyForm = null">Cancel</button>
        <button type="submit" class="btn btn-primary" :disabled="!policyChanged || policyAction.busy.value">Save policy</button>
      </div>
    </form>
  </div>
</template>
