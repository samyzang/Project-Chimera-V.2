<script setup lang="ts">
// Create (POST /llc-profiles) or replace (PUT /llc-profiles/{id}) the LLC profile.
// Credentials count for the GovCon gate only when marked verified.
import { reactive, ref } from 'vue'
import { api } from '../api'
import type { CredentialRecord, LLCProfile, LLCProfileIn, SamEntityStatus } from '../api/types'
import { SAM_STATUS_KEY } from '../api/types'
import { useAction } from '../lib/useAsync'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ profile?: LLCProfile | null }>()
const emit = defineEmits<{ saved: [profile: LLCProfile]; cancel: [] }>()

interface CredentialRow {
  key: string
  verified: boolean
  expires: string
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

function initialCredentials(): CredentialRow[] {
  const stored = props.profile?.active_clearances ?? {}
  return Object.entries(stored)
    .filter(([key]) => key !== SAM_STATUS_KEY)
    .map(([key, value]) => ({
      key,
      verified: isRecord(value) && value.verified === true,
      expires: isRecord(value) && typeof value.expires === 'string' ? value.expires : '',
    }))
}

function initialSam(): SamEntityStatus | null {
  const raw = props.profile?.active_clearances?.[SAM_STATUS_KEY]
  if (!isRecord(raw)) return null
  return {
    registration_active: raw.registration_active === true,
    active_exclusion: raw.active_exclusion === true,
    checked_on: typeof raw.checked_on === 'string' ? raw.checked_on : '',
  }
}

const sam = initialSam()
const form = reactive({
  entity_name: props.profile?.entity_name ?? '',
  uei: props.profile?.uei ?? '',
  cage_code: props.profile?.cage_code ?? '',
  sam_expiration_date: props.profile?.sam_expiration_date ?? '',
  naics_codes: (props.profile?.naics_codes ?? []).join(', '),
  verified_set_asides: (props.profile?.verified_set_asides ?? []).join(', '),
  credentials: initialCredentials(),
  sam_checked: sam !== null,
  sam_registration_active: sam?.registration_active ?? true,
  sam_active_exclusion: sam?.active_exclusion ?? false,
  sam_checked_on: sam?.checked_on ?? '',
})
const action = useAction()
const validation = ref<string | null>(null)

const list = (s: string): string[] => s.split(',').map((x) => x.trim()).filter(Boolean)

function payload(): LLCProfileIn {
  const credentials: Record<string, CredentialRecord> = {}
  for (const row of form.credentials) {
    const key = row.key.trim().toUpperCase()
    if (key) credentials[key] = { verified: row.verified, expires: row.expires || null }
  }
  return {
    entity_name: form.entity_name.trim(),
    uei: form.uei.trim().toUpperCase(),
    cage_code: form.cage_code.trim().toUpperCase(),
    sam_expiration_date: form.sam_expiration_date,
    naics_codes: list(form.naics_codes),
    verified_set_asides: list(form.verified_set_asides),
    credentials,
    sam_status: form.sam_checked
      ? {
          registration_active: form.sam_registration_active,
          active_exclusion: form.sam_active_exclusion,
          checked_on: form.sam_checked_on,
        }
      : null,
  }
}

async function submit(): Promise<void> {
  validation.value = null
  const body = payload()
  if (!/^[A-Z0-9]{12}$/.test(body.uei)) validation.value = 'UEI is 12 letters or digits.'
  else if (!/^[A-Z0-9]{5}$/.test(body.cage_code)) validation.value = 'CAGE code is 5 letters or digits.'
  else if (!body.sam_expiration_date) validation.value = 'SAM expiration date is required.'
  else if (form.sam_checked && !form.sam_checked_on) validation.value = 'Enter the date of the SAM check.'
  if (validation.value) return
  let saved: LLCProfile | null = null
  const ok = await action.run(async () => {
    saved = props.profile
      ? await api.replaceLlcProfile(props.profile.id, body)
      : await api.createLlcProfile(body)
  })
  if (ok && saved) emit('saved', saved)
}
</script>

<template>
  <form @submit.prevent="submit">
    <div class="row g-3">
      <div class="col-md-6">
        <label class="field-label required" for="llc-name">Entity name</label>
        <input id="llc-name" v-model="form.entity_name" class="input" maxlength="255" required />
      </div>
      <div class="col-md-3">
        <label class="field-label required" for="llc-uei">UEI</label>
        <input id="llc-uei" v-model="form.uei" class="input mono" maxlength="12" required />
      </div>
      <div class="col-md-3">
        <label class="field-label required" for="llc-cage">CAGE code</label>
        <input id="llc-cage" v-model="form.cage_code" class="input mono" maxlength="5" required />
      </div>
      <div class="col-md-4">
        <label class="field-label required" for="llc-sam">SAM expiration</label>
        <input id="llc-sam" v-model="form.sam_expiration_date" type="date" class="input" required />
      </div>
      <div class="col-md-4">
        <label class="field-label" for="llc-naics">NAICS codes</label>
        <input id="llc-naics" v-model="form.naics_codes" class="input" placeholder="541511, 541512" />
      </div>
      <div class="col-md-4">
        <label class="field-label" for="llc-sa">Verified set-asides</label>
        <input id="llc-sa" v-model="form.verified_set_asides" class="input" placeholder="Only ones you can document" />
      </div>
    </div>

    <h4 class="mt-4 mb-1">Credentials</h4>
    <p class="text-secondary small mb-2">
      Clearances and certifications such as FCL_SECRET, SPRS or CMMC_L2_SELF. Each counts only when verified.
    </p>
    <div v-for="(row, i) in form.credentials" :key="i" class="row g-2 align-items-center mb-2">
      <div class="col-md-5"><input v-model="row.key" class="input input-sm mono" placeholder="KEY" aria-label="Credential key" /></div>
      <div class="col-md-3"><input v-model="row.expires" type="date" class="input input-sm" aria-label="Expires" /></div>
      <div class="col-md-2">
        <label class="check mb-0"><input v-model="row.verified" type="checkbox" class="check-input" /><span class="check-label">Verified</span></label>
      </div>
      <div class="col-md-2 text-end">
        <button type="button" class="btn btn-sm btn-danger-quiet" @click="form.credentials.splice(i, 1)">Remove</button>
      </div>
    </div>
    <button type="button" class="btn btn-sm" @click="form.credentials.push({ key: '', verified: false, expires: '' })">
      Add credential
    </button>

    <h4 class="mt-4 mb-1">SAM registration check</h4>
    <label class="check">
      <input v-model="form.sam_checked" type="checkbox" class="check-input" />
      <span class="check-label">I checked SAM registration and exclusions</span>
    </label>
    <div v-if="form.sam_checked" class="row g-3 align-items-end">
      <div class="col-md-4">
        <label class="field-label" for="llc-checked">Checked on</label>
        <input id="llc-checked" v-model="form.sam_checked_on" type="date" class="input" />
      </div>
      <div class="col-md-4">
        <label class="check"><input v-model="form.sam_registration_active" type="checkbox" class="check-input" /><span class="check-label">Registration active</span></label>
      </div>
      <div class="col-md-4">
        <label class="check"><input v-model="form.sam_active_exclusion" type="checkbox" class="check-input" /><span class="check-label">Active exclusion</span></label>
      </div>
    </div>

    <div v-if="validation || action.error.value" class="notice tone-danger mt-3 mb-0" role="alert">
      <AppIcon name="alert" class="notice-icon" />
      <div class="notice-content">
        {{ validation ?? action.error.value }}
      </div>
    </div>
    <div class="d-flex justify-content-end gap-2 mt-4">
      <button type="button" class="btn" @click="emit('cancel')">Cancel</button>
      <button type="submit" class="btn btn-primary" :disabled="action.busy.value">
        {{ profile ? 'Replace profile' : 'Create profile' }}
      </button>
    </div>
  </form>
</template>
