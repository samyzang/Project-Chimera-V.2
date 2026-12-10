<script setup lang="ts">
// Intercompany agreements. Money moves between two of the user's entities only
// when a signed, unexpired agreement is recorded on both sides.
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../../api'
import type { IntercompanyAgreement } from '../../api/types'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { formatDate, utcToday } from '../../lib/format'
import { useEntities } from '../../lib/register'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const { entities, entityName, existing } = useEntities()
const agreements = useAsync(async () => {
  const list = entities.data.value ?? []
  const all = await Promise.all(list.map((e) => api.listAgreements(e.id)))
  return all.flat()
}, { immediate: false })
watch(entities.data, () => void agreements.reload())

const today = utcToday()
const active = (a: IntercompanyAgreement): boolean => a.signed_on <= today && (!a.expires_on || a.expires_on >= today)
const rows = computed(() => agreements.data.value ?? [])
function bothSides(a: IntercompanyAgreement): boolean {
  return rows.value.some((b) => b.entity_id === a.counterparty_entity_id && b.counterparty_entity_id === a.entity_id && active(b))
}

// --- record -------------------------------------------------------------------
const recording = ref(false)
const form = reactive({ entity_id: '', counterparty_entity_id: '', signed_on: today, expires_on: '', document_ref: '' })
const record = useAction()
const notice = ref<string | null>(null)
const recordBlocker = computed(() => {
  if (!form.entity_id || !form.counterparty_entity_id) return 'Choose both entities.'
  if (form.entity_id === form.counterparty_entity_id) return 'Choose two different entities.'
  if (!form.signed_on) return 'Enter the date it was signed.'
  if (form.expires_on && form.expires_on < form.signed_on) return 'It cannot expire before it was signed.'
  return null
})
function openRecord(entityId = '', counterpartyId = ''): void {
  record.error.value = null
  Object.assign(form, { entity_id: entityId, counterparty_entity_id: counterpartyId, signed_on: today, expires_on: '', document_ref: '' })
  recording.value = true
}
async function saveRecord(name: string): Promise<void> {
  const ok = await record.run(() =>
    api.recordAgreement(form.entity_id, {
      counterparty_entity_id: form.counterparty_entity_id,
      signed_on: form.signed_on,
      expires_on: form.expires_on || null,
      document_ref: form.document_ref.trim() || null,
      recorded_by: name,
    }),
  )
  if (ok) {
    notice.value = `Agreement recorded on ${entityName(form.entity_id)}'s side.`
    recording.value = false
    await agreements.reload()
  }
}

// --- draft --------------------------------------------------------------------
const draftForm = reactive({ provider: '', recipient: '', services: '', fee_basis: '', signer_name: '' })
const draft = useAction()
const draftText = ref<string | null>(null)
const copied = ref(false)
async function loadDraft(): Promise<void> {
  if (!draftForm.provider || !draftForm.recipient || draftForm.provider === draftForm.recipient) return
  draftText.value = null
  copied.value = false
  await draft.run(async () => {
    const result = await api.draftAgreement(draftForm.provider, {
      counterparty_entity_id: draftForm.recipient,
      services: draftForm.services.trim() || undefined,
      fee_basis: draftForm.fee_basis.trim() || undefined,
      signer_name: draftForm.signer_name.trim() || undefined,
    })
    draftText.value = result.markdown
  })
}
async function copyDraft(): Promise<void> {
  if (!draftText.value) return
  await navigator.clipboard.writeText(draftText.value)
  copied.value = true
}
</script>

<template>
  <div v-if="notice" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      {{ notice }}
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="panel glass-panel mb-3">
    <div class="panel-header">
      <h3 class="panel-title">Recorded agreements</h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm btn-primary" :disabled="existing.length < 2" @click="openRecord()">Record a signed agreement</button>
      </div>
    </div>
    <div class="panel-body small text-secondary py-2">
      A transfer between two of your entities needs a signed, unexpired agreement recorded on both sides.
      Record each side after both entities have signed.
    </div>
    <StateBlock
      :loading="(entities.loading.value || agreements.loading.value) && !agreements.data.value"
      :error="entities.error.value ?? agreements.error.value"
      :empty="rows.length === 0"
      empty-title="No agreements recorded"
      :empty-text="existing.length < 2 ? 'You need at least two entities in the register.' : 'Draft one below, have both entities sign it, then record it.'"
      @retry="entities.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>Entity</th><th>Counterparty</th><th>Signed</th><th>Expires</th><th>Recorded by</th><th>Document</th><th>Status</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in rows" :key="a.id">
              <td class="fw-semibold">{{ entityName(a.entity_id) }}</td>
              <td>{{ entityName(a.counterparty_entity_id) }}</td>
              <td class="text-nowrap">{{ formatDate(a.signed_on) }}</td>
              <td class="text-nowrap">{{ a.expires_on ? formatDate(a.expires_on) : 'No end date' }}</td>
              <td>{{ a.recorded_by }}</td>
              <td class="text-truncate" style="max-width: 14rem">{{ a.document_ref ?? '—' }}</td>
              <td class="text-nowrap">
                <span v-if="!active(a)" class="pill tone-danger">Not in force</span>
                <span v-else-if="bothSides(a)" class="pill tone-success">Both sides recorded</span>
                <template v-else>
                  <span class="pill tone-warning align-middle">Other side missing</span>
                  <button type="button" class="btn btn-sm btn-quiet py-0 ms-1 align-middle" @click="openRecord(a.counterparty_entity_id, a.entity_id)">Record it</button>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header"><h3 class="panel-title">Draft an intercompany services agreement</h3></div>
    <form class="panel-body" @submit.prevent="loadDraft">
      <div class="row g-2">
        <div class="col-md-3">
          <label class="field-label" for="dr-p">Provides the services</label>
          <select id="dr-p" v-model="draftForm.provider" class="select input-sm">
            <option value="" disabled>Choose</option>
            <option v-for="e in existing" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
          </select>
        </div>
        <div class="col-md-3">
          <label class="field-label" for="dr-r">Receives them</label>
          <select id="dr-r" v-model="draftForm.recipient" class="select input-sm">
            <option value="" disabled>Choose</option>
            <option v-for="e in existing" :key="e.id" :value="e.id" :disabled="e.id === draftForm.provider">{{ e.legal_name }}</option>
          </select>
        </div>
        <div class="col-md-6">
          <label class="field-label" for="dr-s">Services (optional)</label>
          <input id="dr-s" v-model="draftForm.services" class="input input-sm" placeholder="the services described in each statement of work" />
        </div>
        <div class="col-md-6">
          <label class="field-label" for="dr-f">Fee basis (optional)</label>
          <input id="dr-f" v-model="draftForm.fee_basis" class="input input-sm" placeholder="cost plus a reasonable markup, at arm's length" />
        </div>
        <div class="col-md-4">
          <label class="field-label" for="dr-n">Signer (optional)</label>
          <input id="dr-n" v-model="draftForm.signer_name" class="input input-sm" placeholder="[member name]" />
        </div>
        <div class="col-md-2 d-flex align-items-end">
          <button type="submit" class="btn btn-sm w-100" :disabled="!draftForm.provider || !draftForm.recipient || draftForm.provider === draftForm.recipient || draft.busy.value">Show draft</button>
        </div>
      </div>
      <div v-if="draft.error.value" class="notice tone-danger mt-3 mb-0" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ draft.error.value }}</div></div>
    </form>
    <div v-if="draftText" class="panel-body">
      <div class="d-flex align-items-center mb-2">
        <span class="small text-secondary">A draft only: have it reviewed, then both entities sign it. Chimera does not sign.</span>
        <button type="button" class="btn btn-sm ms-auto" @click="copyDraft">{{ copied ? 'Copied' : 'Copy' }}</button>
      </div>
      <pre class="draft-text p-3 mb-0" data-test="agreement-draft">{{ draftText }}</pre>
    </div>
  </div>

  <NameConfirmDialog
    v-if="recording"
    title="Record a signed agreement"
    confirm-label="Record"
    :busy="record.busy.value"
    :error="record.error.value"
    :blocker="recordBlocker"
    name-hint="Recorded as the person who entered it."
    @close="recording = false"
    @confirm="saveRecord"
  >
    <p class="small text-secondary">This records one side. Record the counterparty&rsquo;s side too.</p>
    <div class="row g-2">
      <div class="col-md-6">
        <label class="field-label required" for="ag-e">This entity&rsquo;s side</label>
        <select id="ag-e" v-model="form.entity_id" class="select">
          <option value="" disabled>Choose</option>
          <option v-for="e in existing" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
        </select>
      </div>
      <div class="col-md-6">
        <label class="field-label required" for="ag-c">Counterparty</label>
        <select id="ag-c" v-model="form.counterparty_entity_id" class="select">
          <option value="" disabled>Choose</option>
          <option v-for="e in existing" :key="e.id" :value="e.id" :disabled="e.id === form.entity_id">{{ e.legal_name }}</option>
        </select>
      </div>
      <div class="col-md-6">
        <label class="field-label required" for="ag-s">Signed on</label>
        <input id="ag-s" v-model="form.signed_on" type="date" class="input" />
      </div>
      <div class="col-md-6">
        <label class="field-label" for="ag-x">Expires on</label>
        <input id="ag-x" v-model="form.expires_on" type="date" class="input" />
      </div>
      <div class="col-12">
        <label class="field-label" for="ag-d">Where the signed copy is</label>
        <input id="ag-d" v-model="form.document_ref" class="input" placeholder="Path or link to the signed PDF" maxlength="2000" />
      </div>
    </div>
  </NameConfirmDialog>
</template>
