<script setup lang="ts">
// Create an engagement (POST /workloads). Used on its own and to convert an opportunity.
import { reactive, ref } from 'vue'
import { api } from '../api'
import type { CompensationUnit, LLCProfile, Workload, WorkloadCreate } from '../api/types'
import {
  AI_USE_POLICIES,
  DATA_CLASSES,
  EMPLOYMENT_TYPES,
  PAY_BASES,
  WORKLOAD_STATUSES,
} from '../api/types'
import { humanize } from '../lib/format'
import { useAction } from '../lib/useAsync'

const props = defineProps<{
  initial?: Partial<WorkloadCreate>
  llcProfiles: LLCProfile[]
  submitLabel?: string
}>()
const emit = defineEmits<{ created: [workload: Workload]; cancel: [] }>()

const form = reactive({
  company: props.initial?.company ?? '',
  role: props.initial?.role ?? '',
  employment_type: props.initial?.employment_type ?? 'CONTRACT',
  status: props.initial?.status ?? 'SOURCED',
  llc_profile_id: props.initial?.llc_profile_id ?? '',
  compensation_amount: '',
  compensation_unit: '' as CompensationUnit | '',
  currency: 'USD',
  timezone: props.initial?.timezone ?? 'UTC',
  expected_weekly_hours: '' as number | '',
  data_class: '' as WorkloadCreate['data_class'] | '',
  pay_basis: 'SALARIED' as NonNullable<WorkloadCreate['pay_basis']>,
  government_funded: false,
  exclusivity_clause: false,
  disclosure_required: false,
  ai_use_policy: 'UNKNOWN' as NonNullable<WorkloadCreate['ai_use_policy']>,
  approved_ai_tools: '',
  allow_cloud_llm: false,
  jurisdiction: 'US',
})
const action = useAction()
const validation = ref<string | null>(null)

function payload(): WorkloadCreate {
  const body: WorkloadCreate = {
    company: form.company.trim(),
    role: form.role.trim(),
    employment_type: form.employment_type,
    status: form.status,
    currency: form.currency.trim().toUpperCase(),
    timezone: form.timezone.trim() || 'UTC',
    pay_basis: form.pay_basis,
    government_funded: form.government_funded,
    exclusivity_clause: form.exclusivity_clause,
    disclosure_required: form.disclosure_required,
    ai_use_policy: form.ai_use_policy,
    approved_ai_tools: form.approved_ai_tools.split(',').map((t) => t.trim()).filter(Boolean),
    allow_cloud_llm: form.allow_cloud_llm,
    jurisdiction: form.jurisdiction.trim().toUpperCase(),
  }
  if (props.initial?.opportunity_id) body.opportunity_id = props.initial.opportunity_id
  if (props.initial?.source_url) body.source_url = props.initial.source_url
  if (form.llc_profile_id) body.llc_profile_id = form.llc_profile_id
  if (form.compensation_amount.trim()) body.compensation_amount = form.compensation_amount.trim()
  if (form.compensation_unit) body.compensation_unit = form.compensation_unit
  if (form.expected_weekly_hours !== '') body.expected_weekly_hours = form.expected_weekly_hours
  if (form.data_class) body.data_class = form.data_class
  return body
}

async function submit(): Promise<void> {
  validation.value = null
  if (!form.company.trim() || !form.role.trim()) {
    validation.value = 'Company and role are required.'
    return
  }
  if (form.employment_type === 'GOVCON' && !form.llc_profile_id) {
    validation.value = 'A GovCon engagement needs the LLC profile.'
    return
  }
  let created: Workload | null = null
  const ok = await action.run(async () => {
    created = await api.createWorkload(payload())
  })
  if (ok && created) emit('created', created)
}
</script>

<template>
  <form @submit.prevent="submit">
    <div class="row g-3">
      <div class="col-md-6">
        <label class="form-label required" for="wc-company">Company</label>
        <input id="wc-company" v-model="form.company" class="form-control" maxlength="255" required />
      </div>
      <div class="col-md-6">
        <label class="form-label required" for="wc-role">Role</label>
        <input id="wc-role" v-model="form.role" class="form-control" maxlength="255" required />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-type">Employment type</label>
        <select id="wc-type" v-model="form.employment_type" class="form-select">
          <option v-for="t in EMPLOYMENT_TYPES" :key="t" :value="t">{{ t }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-status">Status</label>
        <select id="wc-status" v-model="form.status" class="form-select">
          <option v-for="s in WORKLOAD_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-llc">LLC profile</label>
        <select id="wc-llc" v-model="form.llc_profile_id" class="form-select">
          <option value="">None</option>
          <option v-for="p in llcProfiles" :key="p.id" :value="p.id">{{ p.entity_name }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-comp">Compensation</label>
        <div class="input-group">
          <input id="wc-comp" v-model="form.compensation_amount" class="form-control" inputmode="decimal" placeholder="Amount" />
          <select v-model="form.compensation_unit" class="form-select" aria-label="Per">
            <option value="">per&hellip;</option>
            <option value="hour">hour</option>
            <option value="month">month</option>
            <option value="year">year</option>
            <option value="fixed">fixed</option>
          </select>
        </div>
      </div>
      <div class="col-md-2">
        <label class="form-label" for="wc-cur">Currency</label>
        <input id="wc-cur" v-model="form.currency" class="form-control" maxlength="3" />
      </div>
      <div class="col-md-3">
        <label class="form-label" for="wc-tz">Timezone</label>
        <input id="wc-tz" v-model="form.timezone" class="form-control" placeholder="America/New_York" />
      </div>
      <div class="col-md-3">
        <label class="form-label" for="wc-hours">Hours / week</label>
        <input id="wc-hours" v-model.number="form.expected_weekly_hours" type="number" min="0" max="168" class="form-control" />
      </div>
    </div>

    <h4 class="mt-4 mb-1">Policy profile</h4>
    <p class="text-secondary small mb-3">
      Set what the contract says. A new engagement starts with an UNKNOWN AI policy, which sends
      nothing to any model. After creation, policy changes go through the policy editor only.
    </p>
    <div class="row g-3">
      <div class="col-md-4">
        <label class="form-label" for="wc-ai">AI-use policy</label>
        <select id="wc-ai" v-model="form.ai_use_policy" class="form-select">
          <option v-for="p in AI_USE_POLICIES" :key="p" :value="p">{{ humanize(p) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-dc">Data class</label>
        <select id="wc-dc" v-model="form.data_class" class="form-select" title="Default: FCI for GovCon, otherwise Public">
          <option value="">Default</option>
          <option v-for="d in DATA_CLASSES" :key="d" :value="d">{{ d }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-pay">Pay basis</label>
        <select id="wc-pay" v-model="form.pay_basis" class="form-select">
          <option v-for="p in PAY_BASES" :key="p" :value="p">{{ humanize(p) }}</option>
        </select>
      </div>
      <div class="col-md-8">
        <label class="form-label" for="wc-tools">Approved AI tools</label>
        <input id="wc-tools" v-model="form.approved_ai_tools" class="form-control" placeholder="Comma-separated" />
      </div>
      <div class="col-md-4">
        <label class="form-label" for="wc-jur">Jurisdiction</label>
        <input id="wc-jur" v-model="form.jurisdiction" class="form-control" placeholder="US, DE, US-CA" />
      </div>
      <div class="col-12 d-flex flex-wrap gap-4">
        <label class="form-check mb-0"><input v-model="form.government_funded" type="checkbox" class="form-check-input" /><span class="form-check-label">Government funded</span></label>
        <label class="form-check mb-0"><input v-model="form.exclusivity_clause" type="checkbox" class="form-check-input" /><span class="form-check-label">Exclusivity clause</span></label>
        <label class="form-check mb-0"><input v-model="form.disclosure_required" type="checkbox" class="form-check-input" /><span class="form-check-label">AI disclosure required</span></label>
        <label class="form-check mb-0"><input v-model="form.allow_cloud_llm" type="checkbox" class="form-check-input" /><span class="form-check-label">Cloud models allowed</span></label>
      </div>
    </div>

    <div v-if="validation || action.error.value" class="alert alert-danger mt-3 mb-0" role="alert">
      {{ validation ?? action.error.value }}
    </div>
    <div class="d-flex justify-content-end gap-2 mt-4">
      <button type="button" class="btn" @click="emit('cancel')">Cancel</button>
      <button type="submit" class="btn btn-primary" :disabled="action.busy.value">
        {{ submitLabel ?? 'Create workload' }}
      </button>
    </div>
  </form>
</template>
