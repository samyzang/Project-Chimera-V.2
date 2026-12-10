<script setup lang="ts">
// The affiliation register: every entity the user owns or controls, its good
// standing, EIN and size figures, and the combined size that SBA counts.
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../../api'
import type { EntityStanding, LegalEntity } from '../../api/types'
import EntityRegisterForm from '../../components/EntityRegisterForm.vue'
import ModalDialog from '../../components/ModalDialog.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { entityStatusBadge, formatDate, formatDateTime, humanize, utcToday } from '../../lib/format'
import { formatMoney, moneyInputProblem, normalizeMoneyInput } from '../../lib/money'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const entities = useAsync(() => api.listEntities())
const aggregate = useAsync(() => api.getAggregateSize())
const llcProfiles = useAsync(() => api.listLlcProfiles())
const standings = useAsync(async () => {
  const list = entities.data.value ?? []
  const results = await Promise.all(list.map((e) => api.getStanding(e.id)))
  return new Map<string, EntityStanding>(results.map((r) => [r.entity_id, r]))
}, { immediate: false })
watch(entities.data, () => void standings.reload())

const rows = computed(() => entities.data.value ?? [])
const profileName = (id: string | null): string | null =>
  id ? ((llcProfiles.data.value ?? []).find((p) => p.id === id)?.entity_name ?? 'Unknown profile') : null

async function refresh(): Promise<void> {
  await Promise.all([entities.reload(), aggregate.reload()])
}

// --- dialogs ------------------------------------------------------------------
type DialogKind = 'size' | 'ein' | 'verify' | 'link' | 'review'
const dialog = ref<{ kind: DialogKind; entity: LegalEntity | null } | null>(null)
const registering = ref(false)
const decision = useAction()
const notice = ref<string | null>(null)

const size = reactive({ receipts: '', employees: '' as number | '', asOf: utcToday() })
const einInput = ref('')
const profileId = ref('')
const reviewConfirmed = ref(false)

function open(kind: DialogKind, entity: LegalEntity | null = null): void {
  decision.error.value = null
  dialog.value = { kind, entity }
  if (kind === 'size') {
    size.receipts = entity?.annual_receipts ?? ''
    size.employees = entity?.employee_count ?? ''
    size.asOf = entity?.size_figures_as_of ?? utcToday()
  }
  if (kind === 'ein') einInput.value = entity?.ein ?? ''
  if (kind === 'link') profileId.value = entity?.llc_profile_id ?? ''
  if (kind === 'review') reviewConfirmed.value = false
}

const sizeBlocker = computed(() => {
  const money = moneyInputProblem(size.receipts, { allowZero: true })
  if (money) return `Annual receipts: ${money}`
  if (size.employees === '' || size.employees < 0 || !Number.isInteger(size.employees)) return 'Enter the employee count.'
  if (!size.asOf) return 'Enter the date the figures are as of.'
  return null
})
const einBlocker = computed(() => (/^[0-9]{2}-[0-9]{7}$/.test(einInput.value.trim()) ? null : 'Format: 12-3456789.'))

async function confirm(name: string): Promise<void> {
  const d = dialog.value
  if (!d) return
  const e = d.entity
  const ok = await decision.run(async () => {
    if (d.kind === 'size' && e) {
      await api.recordSize(e.id, {
        annual_receipts: normalizeMoneyInput(size.receipts),
        employee_count: Number(size.employees),
        as_of: size.asOf,
        verified_by: name,
      })
      notice.value = `Size figures for ${e.legal_name} recorded as verified by ${name}.`
    } else if (d.kind === 'ein' && e) {
      await api.recordEin(e.id, einInput.value.trim(), name)
      notice.value = `EIN recorded for ${e.legal_name}. Verify it against the IRS letter before it counts.`
    } else if (d.kind === 'verify' && e) {
      await api.verifyEin(e.id, name)
      notice.value = `EIN of ${e.legal_name} verified by ${name}.`
    } else if (d.kind === 'link' && e) {
      await api.linkLlcProfile(e.id, profileId.value, name)
      notice.value = `${e.legal_name} linked to its SAM profile.`
    } else if (d.kind === 'review') {
      await api.reviewRegister(name)
      notice.value = `Register marked reviewed by ${name}.`
    }
  })
  if (ok) {
    dialog.value = null
    await refresh()
  }
}

async function onRegistered(entity: LegalEntity): Promise<void> {
  registering.value = false
  notice.value = `${entity.legal_name} added to the register.`
  await refresh()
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

  <div class="panel glass-panel mb-3" data-test="aggregate-size">
    <div class="panel-header">
      <h3 class="panel-title">Combined size for SBA</h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm" @click="open('review')">Mark register reviewed</button>
      </div>
    </div>
    <div class="panel-body">
      <p class="text-secondary small mb-3">
        Every entity you own or control counts together for SBA size: their receipts and employees
        are added up (13 CFR 121.103). A small-business representation uses this combined figure,
        never one entity alone.
      </p>
      <StateBlock :loading="aggregate.loading.value && !aggregate.data.value" :error="aggregate.error.value" @retry="aggregate.reload()">
        <template v-if="aggregate.data.value">
          <div v-if="aggregate.data.value.available && aggregate.data.value.size" class="row g-3">
            <div class="col-sm-6 col-lg-3">
              <div class="text-secondary small">Annual receipts, combined</div>
              <div class="figure-value">{{ formatMoney(aggregate.data.value.size.annual_receipts) }}</div>
            </div>
            <div class="col-sm-6 col-lg-3">
              <div class="text-secondary small">Employees, combined</div>
              <div class="figure-value">{{ aggregate.data.value.size.employee_count }}</div>
            </div>
            <div class="col-sm-6 col-lg-3">
              <div class="text-secondary small">Entities counted</div>
              <div class="figure-value">{{ aggregate.data.value.size.entity_ids.length }}</div>
            </div>
            <div class="col-sm-6 col-lg-3 small">
              <div><span class="text-secondary">Oldest figures:</span> {{ formatDate(aggregate.data.value.size.oldest_figures_as_of) }}</div>
              <div><span class="text-secondary">Register reviewed:</span> {{ formatDateTime(aggregate.data.value.size.register_reviewed_at) }}</div>
            </div>
          </div>
          <div v-else class="notice tone-warning mb-0" role="alert">
            <AppIcon name="alert" class="notice-icon" />
            <div class="notice-content">
              <div class="notice-title">Combined size is unavailable</div>
              <div>
                Small-business set-asides are blocked until every entity&rsquo;s figures are verified and
                fresh and you have reviewed the register. Why:
              </div>
              <ul class="mb-0 mt-1">
                <li v-for="b in aggregate.data.value.blockers" :key="b">{{ b }}</li>
              </ul>
            </div>
          </div>
        </template>
      </StateBlock>
    </div>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h3 class="panel-title">Register <span class="text-secondary fw-normal">({{ rows.length }})</span></h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm btn-primary" @click="registering = true">Register an existing entity</button>
      </div>
    </div>
    <StateBlock
      :loading="entities.loading.value && !entities.data.value"
      :error="entities.error.value"
      :empty="rows.length === 0"
      empty-title="The register is empty"
      empty-text="Add every entity you already own or control. Combined size and bids stay blocked until you do."
      @retry="entities.reload()"
    >
      <template #empty-action>
        <button type="button" class="btn btn-primary" @click="registering = true">Register an existing entity</button>
      </template>
      <div class="panel-sheet table-scroll">
        <table class="data-table" data-test="register-table">
          <thead>
            <tr>
              <th>Entity</th>
              <th>Status</th>
              <th>States</th>
              <th>EIN</th>
              <th>Good standing</th>
              <th>Size figures</th>
              <th class="w-1"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="e in rows" :key="e.id" class="align-top">
              <td style="min-width: 15rem">
                <div class="fw-semibold">{{ e.legal_name }}</div>
                <div class="text-secondary small">
                  {{ e.entity_type === 'LLC' ? 'LLC' : humanize(e.entity_type) }} &middot; {{ humanize(e.tax_classification) }}
                  &middot; {{ e.origin === 'EXTERNAL' ? 'yours already' : 'prepared by Chimera' }}
                </div>
                <div v-if="e.dba_names.length" class="small">DBA: {{ e.dba_names.join(', ') }}</div>
                <div class="small">
                  <span v-if="e.govcon_intended" class="pill tone-info me-1">GovCon</span>
                  <span v-if="profileName(e.llc_profile_id)" class="text-secondary">SAM: {{ profileName(e.llc_profile_id) }}</span>
                </div>
              </td>
              <td><span class="pill" :class="entityStatusBadge[e.status]">{{ humanize(e.status) }}</span></td>
              <td class="small text-nowrap">
                <div>Formed in <strong>{{ e.formation_state }}</strong></div>
                <div class="text-secondary">
                  {{ e.foreign_qualified_states.length ? `Qualified in ${e.foreign_qualified_states.join(', ')}` : 'No foreign qualifications' }}
                </div>
              </td>
              <td class="small text-nowrap">
                <template v-if="e.ein">
                  <div class="mono">{{ e.ein }}</div>
                  <span v-if="e.ein_verified_at" class="pill tone-success" :title="`Verified by ${e.ein_verified_by} ${formatDateTime(e.ein_verified_at)}`">Verified</span>
                  <span v-else class="pill tone-warning">Not verified</span>
                </template>
                <span v-else class="text-secondary">None recorded</span>
              </td>
              <td class="small" style="min-width: 14rem">
                <template v-if="standings.data.value?.get(e.id)">
                  <span v-if="standings.data.value.get(e.id)?.in_good_standing" class="pill tone-success">In good standing</span>
                  <template v-else>
                    <span class="pill tone-danger">Not in good standing</span>
                    <ul class="list-unstyled mb-0 mt-1 text-danger">
                      <li v-for="r in standings.data.value.get(e.id)?.reasons" :key="r">{{ r }}</li>
                    </ul>
                  </template>
                </template>
                <span v-else-if="standings.error.value" class="text-danger">Could not check: {{ standings.error.value }}</span>
                <span v-else class="text-secondary">Checking&hellip;</span>
              </td>
              <td class="small" style="min-width: 12rem">
                <template v-if="e.size_verified_at">
                  <div>{{ formatMoney(e.annual_receipts) }} &middot; {{ e.employee_count }} employees</div>
                  <div class="text-secondary">as of {{ formatDate(e.size_figures_as_of) }}, verified by {{ e.size_verified_by }}</div>
                </template>
                <span v-else class="pill tone-danger">Not verified</span>
                <div v-if="e.register_reviewed_at" class="text-secondary">Reviewed {{ formatDate(e.register_reviewed_at) }}</div>
              </td>
              <td>
                <div class="d-flex flex-wrap gap-1 justify-content-end" style="width: 11.5rem">
                  <button type="button" class="btn btn-sm" @click="open('size', e)">Size</button>
                  <button v-if="e.ein && !e.ein_verified_at" type="button" class="btn btn-sm btn-secondary" @click="open('verify', e)">Verify EIN</button>
                  <button type="button" class="btn btn-sm" @click="open('ein', e)">{{ e.ein ? 'Change EIN' : 'Record EIN' }}</button>
                  <button type="button" class="btn btn-sm" @click="open('link', e)">SAM profile</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <ModalDialog v-if="registering" title="Register an existing entity" size="lg" @close="registering = false">
    <EntityRegisterForm :llc-profiles="llcProfiles.data.value ?? []" @created="onRegistered" @cancel="registering = false" />
  </ModalDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'size' && dialog.entity"
    :title="`Size figures for ${dialog.entity.legal_name}`"
    confirm-label="Record verified figures"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="sizeBlocker"
    name-hint="Recorded as the person who verified these figures."
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="text-secondary small">
      Enter figures you checked against the books. They feed the combined SBA size and go stale after the
      configured age.
    </p>
    <div class="row g-3">
      <div class="col-md-6">
        <label class="field-label required" for="sz-r">Annual receipts (USD)</label>
        <input id="sz-r" v-model="size.receipts" class="input" inputmode="decimal" placeholder="250000.00" />
      </div>
      <div class="col-md-3">
        <label class="field-label required" for="sz-e">Employees</label>
        <input id="sz-e" v-model.number="size.employees" type="number" min="0" step="1" class="input" />
      </div>
      <div class="col-md-3">
        <label class="field-label required" for="sz-d">As of</label>
        <input id="sz-d" v-model="size.asOf" type="date" class="input" />
      </div>
    </div>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'ein' && dialog.entity"
    :title="`EIN for ${dialog.entity.legal_name}`"
    confirm-label="Record EIN"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="einBlocker"
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="text-secondary small">
      You apply for the EIN yourself as the responsible party; Chimera never uses the IRS tool. A new
      or changed EIN is unverified until you verify it against the IRS confirmation letter (CP 575).
    </p>
    <label class="field-label required" for="ein-in">EIN</label>
    <input id="ein-in" v-model="einInput" class="input mono" placeholder="12-3456789" />
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'verify' && dialog.entity"
    :title="`Verify the EIN of ${dialog.entity.legal_name}`"
    confirm-label="I checked it: verify"
    variant="success"
    :busy="decision.busy.value"
    :error="decision.error.value"
    name-hint="Recorded as the person who checked the IRS letter."
    @close="dialog = null"
    @confirm="confirm"
  >
    <p>
      Compare <span class="mono fw-semibold">{{ dialog.entity.ein }}</span> with the IRS confirmation letter
      (CP 575) for {{ dialog.entity.legal_name }}. Verify only if they match exactly.
    </p>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'link' && dialog.entity"
    :title="`SAM profile for ${dialog.entity.legal_name}`"
    confirm-label="Link profile"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="profileId ? null : 'Choose a profile.'"
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="text-secondary small">
      Link the verified SAM registration you entered under Workloads &rarr; LLC profiles. You register in
      SAM.gov yourself, as the entity administrator.
    </p>
    <label class="field-label required" for="lp-sel">LLC profile</label>
    <select id="lp-sel" v-model="profileId" class="select">
      <option value="" disabled>Choose a profile</option>
      <option v-for="p in llcProfiles.data.value ?? []" :key="p.id" :value="p.id">{{ p.entity_name }} &middot; UEI {{ p.uei }}</option>
    </select>
    <div v-if="!(llcProfiles.data.value ?? []).length" class="field-hint">No LLC profiles yet. Add one on the Workloads screen.</div>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'review'"
    title="Mark the register reviewed"
    confirm-label="Mark reviewed"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="reviewConfirmed ? null : 'Tick the confirmation first.'"
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="text-secondary small">
      Size representations need a recent review. Check the list against every entity you own or control,
      including ones you hold with others or do not use for this work.
    </p>
    <label class="check">
      <input v-model="reviewConfirmed" type="checkbox" class="check-input" />
      <span class="check-label">The register lists every entity I own or control ({{ rows.length }} entered).</span>
    </label>
  </NameConfirmDialog>
</template>
