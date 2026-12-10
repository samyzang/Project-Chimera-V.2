<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '../api'
import type { LLCProfile, Workload } from '../api/types'
import LlcProfileForm from '../components/LlcProfileForm.vue'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import WorkloadCreateForm from '../components/WorkloadCreateForm.vue'
import WorkloadEditForm from '../components/WorkloadEditForm.vue'
import { aiPolicyBadge, dataClassBadge, formatDate, humanize, workloadStatusBadge } from '../lib/format'
import { useAsync } from '../lib/useAsync'

const workloads = useAsync(() => api.listWorkloads())
const llcProfiles = useAsync(() => api.listLlcProfiles())
const compliance = useAsync(() => api.getCompliance())

const llcName = (id: string | null): string | null =>
  id ? (llcProfiles.data.value ?? []).find((p) => p.id === id)?.entity_name ?? 'Unknown profile' : null

const samDays = computed(() => {
  const map = new Map<string, { days: number; alert: boolean }>()
  for (const s of compliance.data.value?.sam_registrations ?? []) {
    map.set(s.llc_profile_id, { days: s.days_left, alert: s.alert })
  }
  return map
})

function credentialKeys(p: LLCProfile): { key: string; verified: boolean }[] {
  return Object.entries(p.active_clearances)
    .filter(([k]) => k !== 'SAM_ENTITY_STATUS')
    .map(([key, v]) => ({
      key,
      verified: typeof v === 'object' && v !== null && (v as { verified?: unknown }).verified === true,
    }))
}

const creating = ref(false)
const editing = ref<Workload | null>(null)
const llcEditing = ref<LLCProfile | null | 'new'>(null)

async function afterWorkloadChange(): Promise<void> {
  await workloads.reload()
}
async function onCreated(): Promise<void> {
  creating.value = false
  await afterWorkloadChange()
}
async function onLlcSaved(): Promise<void> {
  llcEditing.value = null
  await Promise.all([llcProfiles.reload(), compliance.reload()])
}
</script>

<template>
  <header class="page-head">
    <div class="page-head-text">
      <h1 class="page-title">Workloads and LLC profiles</h1>
      <p class="page-lede">Engagements and their policy profiles. A new engagement sends nothing to any model until you set its AI policy.</p>
    </div>
    <div class="page-tools">
      <button type="button" class="btn btn-primary" @click="creating = true">New workload</button>
    </div>
  </header>

  <div class="panel glass-panel mb-3">
    <div class="panel-header">
      <h3 class="panel-title">Workloads</h3>
    </div>
    <StateBlock
      :loading="workloads.loading.value && !workloads.data.value"
      :error="workloads.error.value"
      :empty="(workloads.data.value ?? []).length === 0"
      empty-title="No workloads yet"
      empty-text="Create one when you win an engagement, or convert an opportunity."
      @retry="workloads.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Engagement</th>
              <th>Type</th>
              <th>Status</th>
              <th>AI policy</th>
              <th>Data</th>
              <th>Pay basis</th>
              <th>Timezone</th>
              <th class="w-1"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="w in workloads.data.value ?? []" :key="w.id">
              <td>
                <div class="fw-semibold">{{ w.company }}</div>
                <div class="text-secondary small">
                  {{ w.role }}<span v-if="w.llc_profile_id"> &middot; via {{ llcName(w.llc_profile_id) }}</span>
                </div>
              </td>
              <td><span class="pill tone-neutral">{{ w.employment_type }}</span></td>
              <td><span class="pill" :class="workloadStatusBadge[w.status]">{{ humanize(w.status) }}</span></td>
              <td>
                <span class="pill" :class="aiPolicyBadge[w.ai_use_policy]">{{ humanize(w.ai_use_policy) }}</span>
                <div v-if="w.ai_use_policy === 'UNKNOWN'" class="small text-danger mt-1">Nothing reaches a model</div>
                <div v-else-if="w.allow_cloud_llm" class="small text-secondary mt-1">Cloud models allowed</div>
              </td>
              <td>
                <span class="pill" :class="dataClassBadge[w.data_class]">{{ w.data_class }}</span>
                <span v-if="w.disclosure_required" class="pill tone-info ms-1">Disclosure</span>
              </td>
              <td class="small">{{ humanize(w.pay_basis) }}</td>
              <td class="small text-secondary">{{ w.timezone }}</td>
              <td><button type="button" class="btn btn-sm" @click="editing = w">Edit</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h3 class="panel-title">LLC profiles</h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm" @click="llcEditing = 'new'">New LLC profile</button>
      </div>
    </div>
    <StateBlock
      :loading="llcProfiles.loading.value && !llcProfiles.data.value"
      :error="llcProfiles.error.value"
      :empty="(llcProfiles.data.value ?? []).length === 0"
      empty-title="No LLC profile"
      empty-text="Needed only if you bid on government work. The GovCon gate ignores anything not verified."
      @retry="llcProfiles.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Entity</th>
              <th>UEI / CAGE</th>
              <th>SAM expires</th>
              <th>NAICS</th>
              <th>Set-asides</th>
              <th>Credentials</th>
              <th class="w-1"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in llcProfiles.data.value ?? []" :key="p.id">
              <td class="fw-semibold">{{ p.entity_name }}</td>
              <td class="mono">{{ p.uei }} / {{ p.cage_code }}</td>
              <td class="text-nowrap">
                {{ formatDate(p.sam_expiration_date) }}
                <span
                  v-if="samDays.get(p.id)"
                  class="pill ms-1"
                  :class="samDays.get(p.id)?.alert ? 'tone-danger' : 'tone-success'"
                >{{ samDays.get(p.id)?.days }} d</span>
              </td>
              <td class="small">{{ p.naics_codes.join(', ') || '—' }}</td>
              <td class="small">{{ p.verified_set_asides.join(', ') || '—' }}</td>
              <td class="small">
                <span
                  v-for="c in credentialKeys(p)"
                  :key="c.key"
                  class="pill me-1"
                  :class="c.verified ? 'tone-success' : 'tone-neutral'"
                  :title="c.verified ? 'Verified' : 'Not verified: ignored by the gate'"
                >{{ c.key }}</span>
                <span v-if="!credentialKeys(p).length" class="text-secondary">&mdash;</span>
              </td>
              <td><button type="button" class="btn btn-sm" @click="llcEditing = p">Edit</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <ModalDialog v-if="creating" title="New workload" size="lg" @close="creating = false">
    <WorkloadCreateForm :llc-profiles="llcProfiles.data.value ?? []" @created="onCreated" @cancel="creating = false" />
  </ModalDialog>
  <ModalDialog v-if="editing" :title="`Edit ${editing.company}`" size="lg" @close="editing = null">
    <WorkloadEditForm
      :workload="editing"
      :llc-name="llcName(editing.llc_profile_id)"
      @saved="afterWorkloadChange"
      @cancel="editing = null"
    />
  </ModalDialog>
  <ModalDialog
    v-if="llcEditing"
    :title="llcEditing === 'new' ? 'New LLC profile' : `Edit ${llcEditing.entity_name}`"
    size="lg"
    @close="llcEditing = null"
  >
    <LlcProfileForm
      :profile="llcEditing === 'new' ? null : llcEditing"
      @saved="onLlcSaved"
      @cancel="llcEditing = null"
    />
  </ModalDialog>
</template>
