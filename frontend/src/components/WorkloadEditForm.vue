<script setup lang="ts">
// Edit an engagement. Operating details go to PATCH /workloads/{id}; policy fields
// change only through PATCH /workloads/{id}/policy. Company, role, employment
// type and LLC profile cannot be changed through the API, so they are read-only.
import { computed, reactive, ref } from 'vue'
import { api } from '../api'
import type { Workload, WorkloadPolicy, WorkloadPolicyUpdate, WorkloadUpdate } from '../api/types'
import { AI_USE_POLICIES, DATA_CLASSES, PAY_BASES, WORKLOAD_STATUSES } from '../api/types'
import { humanize } from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'

const props = defineProps<{ workload: Workload; llcName: string | null }>()
const emit = defineEmits<{ saved: []; cancel: [] }>()

const tab = ref<'details' | 'policy'>('details')

// --- operating details --------------------------------------------------------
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
const detailsAction = useAction()
const detailsSaved = ref(false)

function detailsPayload(): WorkloadUpdate {
  const body: WorkloadUpdate = {}
  if (details.status !== props.workload.status) body.status = details.status
  if (details.timezone.trim() && details.timezone.trim() !== props.workload.timezone) {
    body.timezone = details.timezone.trim()
  }
  if (details.expected_weekly_hours !== '') body.expected_weekly_hours = details.expected_weekly_hours
  if (details.competitors.trim()) {
    body.competitors = details.competitors.split(',').map((c) => c.trim()).filter(Boolean)
  }
  const decimals = [
    'compensation_amount',
    'retirement_deferral_ytd',
    'subcontract_paid_total',
    'subcontract_paid_to_others',
  ] as const
  for (const key of decimals) {
    if (details[key].trim()) body[key] = details[key].trim()
  }
  if (details.retirement_deferral_year !== '') body.retirement_deferral_year = details.retirement_deferral_year
  return body
}
const detailsChanged = computed(() => Object.keys(detailsPayload()).length > 0)

async function saveDetails(): Promise<void> {
  detailsSaved.value = false
  const ok = await detailsAction.run(() => api.updateWorkload(props.workload.id, detailsPayload()))
  if (ok) {
    detailsSaved.value = true
    emit('saved')
  }
}

// --- policy ------------------------------------------------------------------
const policy = useAsync(() => api.readPolicy(props.workload.id))
const policyForm = reactive<{ value: (Omit<WorkloadPolicy, 'approved_ai_tools'> & { approved_ai_tools: string }) | null }>({
  value: null,
})
const policyAction = useAction()
const policySaved = ref(false)

function startPolicyEdit(): void {
  const p = policy.data.value
  if (p) policyForm.value = { ...p, approved_ai_tools: p.approved_ai_tools.join(', ') }
}

function policyPayload(): WorkloadPolicyUpdate {
  const p = policy.data.value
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
  let updated: WorkloadPolicy | null = null
  const ok = await policyAction.run(async () => {
    updated = await api.updatePolicy(props.workload.id, policyPayload())
  })
  if (ok && updated) {
    policy.data.value = updated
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

  <form v-if="tab === 'details'" @submit.prevent="saveDetails">
    <div class="row g-3">
      <div class="col-md-6">
        <label class="form-label" for="we-status">Status</label>
        <select id="we-status" v-model="details.status" class="form-select">
          <option v-for="s in WORKLOAD_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
      </div>
      <div class="col-md-6">
        <label class="form-label" for="we-tz">Timezone</label>
        <input id="we-tz" v-model="details.timezone" class="form-control" />
      </div>
    </div>
    <p class="text-secondary small mt-3 mb-2">
      The API does not return the fields below. Leave a field blank to keep its current value.
    </p>
    <div class="row g-3">
      <div class="col-md-4">
        <label class="form-label" for="we-hours">Hours / week</label>
        <input id="we-hours" v-model.number="details.expected_weekly_hours" type="number" min="0" max="168" class="form-control" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-comp">Compensation amount</label>
        <input id="we-comp" v-model="details.compensation_amount" class="form-control" inputmode="decimal" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-competitors">Competitors</label>
        <input id="we-competitors" v-model="details.competitors" class="form-control" placeholder="Comma-separated" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-def">401(k) deferral YTD</label>
        <input id="we-def" v-model="details.retirement_deferral_ytd" class="form-control" inputmode="decimal" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-defy">Deferral year</label>
        <input id="we-defy" v-model.number="details.retirement_deferral_year" type="number" min="2000" max="2100" class="form-control" />
      </div>
      <div class="col-md-4"></div>
      <div class="col-md-4">
        <label class="form-label" for="we-subt">Subcontract: paid total</label>
        <input id="we-subt" v-model="details.subcontract_paid_total" class="form-control" inputmode="decimal" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="we-subo">Subcontract: paid to others</label>
        <input id="we-subo" v-model="details.subcontract_paid_to_others" class="form-control" inputmode="decimal" />
      </div>
    </div>
    <div v-if="detailsAction.error.value" class="alert alert-danger mt-3 mb-0">{{ detailsAction.error.value }}</div>
    <div v-if="detailsSaved" class="alert alert-success mt-3 mb-0">Saved.</div>
    <div class="d-flex justify-content-end gap-2 mt-3">
      <button type="button" class="btn" @click="emit('cancel')">Close</button>
      <button type="submit" class="btn btn-primary" :disabled="!detailsChanged || detailsAction.busy.value">Save details</button>
    </div>
  </form>

  <div v-else>
    <div v-if="policy.error.value" class="alert alert-danger">{{ policy.error.value }}</div>
    <div v-else-if="!policy.data.value" class="text-secondary">Loading policy&hellip;</div>
    <template v-else-if="!policyForm.value">
      <dl class="row small mb-0">
        <dt class="col-sm-4">AI-use policy</dt><dd class="col-sm-8">{{ humanize(policy.data.value.ai_use_policy) }}</dd>
        <dt class="col-sm-4">Approved AI tools</dt><dd class="col-sm-8">{{ policy.data.value.approved_ai_tools.join(', ') || '—' }}</dd>
        <dt class="col-sm-4">Cloud models allowed</dt><dd class="col-sm-8">{{ policy.data.value.allow_cloud_llm ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Data class</dt><dd class="col-sm-8">{{ policy.data.value.data_class }}</dd>
        <dt class="col-sm-4">Pay basis</dt><dd class="col-sm-8">{{ humanize(policy.data.value.pay_basis) }}</dd>
        <dt class="col-sm-4">Government funded</dt><dd class="col-sm-8">{{ policy.data.value.government_funded ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Exclusivity clause</dt><dd class="col-sm-8">{{ policy.data.value.exclusivity_clause ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">AI disclosure required</dt><dd class="col-sm-8">{{ policy.data.value.disclosure_required ? 'Yes' : 'No' }}</dd>
        <dt class="col-sm-4">Jurisdiction</dt><dd class="col-sm-8">{{ policy.data.value.jurisdiction }}</dd>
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
          <select id="wp-ai" v-model="policyForm.value.ai_use_policy" class="form-select">
            <option v-for="p in AI_USE_POLICIES" :key="p" :value="p">{{ humanize(p) }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-dc">Data class</label>
          <select id="wp-dc" v-model="policyForm.value.data_class" class="form-select">
            <option v-for="d in DATA_CLASSES" :key="d" :value="d">{{ d }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-pay">Pay basis</label>
          <select id="wp-pay" v-model="policyForm.value.pay_basis" class="form-select">
            <option v-for="p in PAY_BASES" :key="p" :value="p">{{ humanize(p) }}</option>
          </select>
        </div>
        <div class="col-md-8">
          <label class="form-label" for="wp-tools">Approved AI tools</label>
          <input id="wp-tools" v-model="policyForm.value.approved_ai_tools" class="form-control" placeholder="Comma-separated" />
        </div>
        <div class="col-md-4">
          <label class="form-label" for="wp-jur">Jurisdiction</label>
          <input id="wp-jur" v-model="policyForm.value.jurisdiction" class="form-control" />
        </div>
        <div class="col-12 d-flex flex-wrap gap-4">
          <label class="form-check mb-0"><input v-model="policyForm.value.government_funded" type="checkbox" class="form-check-input" /><span class="form-check-label">Government funded</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.value.exclusivity_clause" type="checkbox" class="form-check-input" /><span class="form-check-label">Exclusivity clause</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.value.disclosure_required" type="checkbox" class="form-check-input" /><span class="form-check-label">AI disclosure required</span></label>
          <label class="form-check mb-0"><input v-model="policyForm.value.allow_cloud_llm" type="checkbox" class="form-check-input" /><span class="form-check-label">Cloud models allowed</span></label>
        </div>
      </div>
      <div v-if="policyAction.error.value" class="alert alert-danger mt-3 mb-0">{{ policyAction.error.value }}</div>
      <div class="d-flex justify-content-end gap-2 mt-3">
        <button type="button" class="btn" @click="policyForm.value = null">Cancel</button>
        <button type="submit" class="btn btn-primary" :disabled="!policyChanged || policyAction.busy.value">Save policy</button>
      </div>
    </form>
  </div>
</template>
