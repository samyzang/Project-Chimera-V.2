<script setup lang="ts">
// Enter an entity the user already owns into the affiliation register (POST /entities).
import { computed, reactive } from 'vue'
import { api } from '../api'
import type { EntityIn, LegalEntity, LLCProfile } from '../api/types'
import { ENTITY_TYPES, REGISTERABLE_ENTITY_STATUSES, TAX_CLASSIFICATIONS } from '../api/types'
import { humanize } from '../lib/format'
import { useAction } from '../lib/useAsync'
import AppIcon from './AppIcon.vue'

defineProps<{ llcProfiles: LLCProfile[] }>()
const emit = defineEmits<{ created: [entity: LegalEntity]; cancel: [] }>()

const STATE_RE = /^[A-Z]{2}$/
const EIN_RE = /^[0-9]{2}-[0-9]{7}$/

const form = reactive({
  legal_name: '',
  entity_type: 'LLC' as EntityIn['entity_type'],
  tax_classification: 'DISREGARDED' as EntityIn['tax_classification'],
  formation_state: '',
  foreign_qualified_states: '',
  dba_names: '',
  status: 'ACTIVE' as EntityIn['status'],
  formed_on: '',
  ein: '',
  govcon_intended: false,
  llc_profile_id: '',
})

const list = (text: string): string[] => text.split(',').map((s) => s.trim()).filter(Boolean)
const states = computed(() => list(form.foreign_qualified_states.toUpperCase()))

const problems = computed(() => {
  const p: Record<string, string> = {}
  if (!form.legal_name.trim()) p.legal_name = 'Enter the legal name exactly as the state has it.'
  if (!STATE_RE.test(form.formation_state.trim().toUpperCase())) p.formation_state = 'Two-letter state code, like DE.'
  if (states.value.some((s) => !STATE_RE.test(s))) p.foreign = 'Two-letter state codes, separated by commas.'
  if (form.ein.trim() && !EIN_RE.test(form.ein.trim())) p.ein = 'Format: 12-3456789.'
  return p
})

const action = useAction()

async function submit(): Promise<void> {
  if (Object.keys(problems.value).length) return
  const body: EntityIn = {
    legal_name: form.legal_name.trim(),
    entity_type: form.entity_type,
    tax_classification: form.tax_classification,
    formation_state: form.formation_state.trim().toUpperCase(),
    foreign_qualified_states: states.value,
    dba_names: list(form.dba_names),
    status: form.status,
    formed_on: form.formed_on || null,
    ein: form.ein.trim() || null,
    govcon_intended: form.govcon_intended,
    llc_profile_id: form.llc_profile_id || null,
  }
  let created: LegalEntity | null = null
  const ok = await action.run(async () => {
    created = await api.registerEntity(body)
  })
  if (ok && created) emit('created', created)
}
</script>

<template>
  <form @submit.prevent="submit">
    <p class="text-secondary small">
      For an entity you already own or control. Every one of them counts toward your SBA size, so
      enter all of them, including ones you do not use for this work.
    </p>
    <div class="row g-3">
      <div class="col-md-8">
        <label class="field-label required" for="en-name">Legal name</label>
        <input id="en-name" v-model="form.legal_name" class="input" :class="{ 'is-invalid': form.legal_name && problems.legal_name }" placeholder="Acme Consulting LLC" />
      </div>
      <div class="col-md-4">
        <label class="field-label" for="en-status">Status</label>
        <select id="en-status" v-model="form.status" class="select">
          <option v-for="s in REGISTERABLE_ENTITY_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="field-label" for="en-type">Type</label>
        <select id="en-type" v-model="form.entity_type" class="select">
          <option v-for="t in ENTITY_TYPES" :key="t" :value="t">{{ t === 'LLC' ? 'LLC' : humanize(t) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="field-label" for="en-tax">Tax classification</label>
        <select id="en-tax" v-model="form.tax_classification" class="select">
          <option v-for="t in TAX_CLASSIFICATIONS" :key="t" :value="t">{{ humanize(t) }}</option>
        </select>
      </div>
      <div class="col-md-4">
        <label class="field-label" for="en-formed">Formed on</label>
        <input id="en-formed" v-model="form.formed_on" type="date" class="input" />
      </div>
      <div class="col-md-4">
        <label class="field-label required" for="en-state">Formation state</label>
        <input id="en-state" v-model="form.formation_state" class="input text-uppercase" maxlength="2" :class="{ 'is-invalid': form.formation_state && problems.formation_state }" placeholder="DE" />
        <div class="field-error">{{ problems.formation_state }}</div>
      </div>
      <div class="col-md-8">
        <label class="field-label" for="en-foreign">Foreign-qualified in</label>
        <input id="en-foreign" v-model="form.foreign_qualified_states" class="input text-uppercase" :class="{ 'is-invalid': problems.foreign }" placeholder="CA, NY" />
        <div class="field-error">{{ problems.foreign }}</div>
      </div>
      <div class="col-md-8">
        <label class="field-label" for="en-dba">Assumed names (DBAs)</label>
        <input id="en-dba" v-model="form.dba_names" class="input" placeholder="Comma-separated" />
      </div>
      <div class="col-md-4">
        <label class="field-label" for="en-ein">EIN</label>
        <input id="en-ein" v-model="form.ein" class="input mono" :class="{ 'is-invalid': problems.ein }" placeholder="12-3456789" />
        <div class="field-error">{{ problems.ein }}</div>
        <div class="field-hint">Counts only after you verify it against the IRS letter.</div>
      </div>
      <div class="col-md-8">
        <label class="field-label" for="en-llc">SAM profile (LLC profile)</label>
        <select id="en-llc" v-model="form.llc_profile_id" class="select">
          <option value="">None</option>
          <option v-for="p in llcProfiles" :key="p.id" :value="p.id">{{ p.entity_name }} &middot; UEI {{ p.uei }}</option>
        </select>
      </div>
      <div class="col-md-4 d-flex align-items-end">
        <label class="check mb-2">
          <input v-model="form.govcon_intended" type="checkbox" class="check-input" />
          <span class="check-label">Will bid on government work</span>
        </label>
      </div>
    </div>
    <div v-if="action.error.value" class="notice tone-danger mt-3 mb-0" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ action.error.value }}</div></div>
    <div class="d-flex justify-content-end gap-2 mt-3">
      <button type="button" class="btn" @click="emit('cancel')">Cancel</button>
      <button type="submit" class="btn btn-primary" :disabled="Object.keys(problems).length > 0 || action.busy.value">Register entity</button>
    </div>
  </form>
</template>
