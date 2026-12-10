<script setup lang="ts">
// Presence is read-only by design: it comes only from real calendar blocks and
// activity the user's own device reports. There is no control here to set it.
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../api'
import type { TimeEntry, Timesheet } from '../api/types'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import {
  complianceLevelBadge,
  formatDate,
  formatDateTime,
  formatNumber,
  humanize,
  presenceBadge,
} from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'

const presence = useAsync(() => api.getPresence())
const workloads = useAsync(() => api.listWorkloads())
const compliance = useAsync(() => api.getCompliance())

const company = (id: string): string =>
  (workloads.data.value ?? []).find((w) => w.id === id)?.company ?? id.slice(0, 8)

function isoDay(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
const today = new Date()
const filters = reactive({
  workload_id: '',
  from: isoDay(new Date(today.getTime() - 13 * 86400000)),
  to: isoDay(today),
})
/** Local calendar day boundaries as aware ISO timestamps; `to` is inclusive. */
function rangeIso(): { from: string; to: string } {
  const from = new Date(`${filters.from}T00:00:00`)
  const to = new Date(`${filters.to}T00:00:00`)
  to.setDate(to.getDate() + 1)
  return { from: from.toISOString(), to: to.toISOString() }
}
const entries = useAsync(() =>
  api.listTimeEntries({ ...rangeIso(), workload_id: filters.workload_id || undefined }),
)
watch(filters, () => void entries.reload())

const rows = computed<TimeEntry[]>(() => entries.data.value?.items ?? [])
const billableHours = computed(() =>
  rows.value.filter((e) => e.billable).reduce((sum, e) => sum + e.hours, 0),
)

// --- add an entry -------------------------------------------------------------
const adding = ref(false)
const entry = reactive({
  workload_id: '',
  started_at: '',
  ended_at: '',
  billable: 'default' as 'default' | 'yes' | 'no',
  certified: false,
  description: '',
})
const addAction = useAction()
async function addEntry(): Promise<void> {
  const ok = await addAction.run(() =>
    api.createTimeEntry({
      workload_id: entry.workload_id,
      started_at: new Date(entry.started_at).toISOString(),
      ended_at: new Date(entry.ended_at).toISOString(),
      billable: entry.billable === 'default' ? null : entry.billable === 'yes',
      certified: entry.certified,
      description: entry.description.trim() || null,
    }),
  )
  if (ok) {
    adding.value = false
    entry.description = ''
    await Promise.all([entries.reload(), compliance.reload()])
  }
}
const entryInvalid = computed(
  () => !entry.workload_id || !entry.started_at || !entry.ended_at || entry.ended_at <= entry.started_at,
)

// --- timesheet ------------------------------------------------------------------
const timesheet = ref<Timesheet | null>(null)
const sheetAction = useAction()
async function exportTimesheet(): Promise<void> {
  if (!filters.workload_id) return
  const { from, to } = rangeIso()
  timesheet.value = null
  await sheetAction.run(async () => {
    timesheet.value = await api.getTimesheet(filters.workload_id, from, to)
  })
}
</script>

<template>
  <div class="page-header d-print-none">
    <div class="container-xl">
      <h2 class="page-title">Presence and ledger</h2>
      <div class="text-secondary mt-1">Honest presence, and hours that are billed to one payer only.</div>
    </div>
  </div>

  <div class="page-body">
    <div class="container-xl">
      <div class="row g-3 mb-3">
        <div class="col-lg-4">
          <div class="card h-100">
            <div class="card-header">
              <h3 class="card-title">Current presence</h3>
              <div class="card-actions">
                <button type="button" class="btn btn-sm" :disabled="presence.loading.value" @click="presence.reload()">Refresh</button>
              </div>
            </div>
            <StateBlock :loading="presence.loading.value && !presence.data.value" :error="presence.error.value" @retry="presence.reload()">
              <div v-if="presence.data.value" class="card-body">
                <div class="d-flex align-items-center gap-3 mb-2">
                  <span class="badge fs-3 px-3 py-2" :class="presenceBadge[presence.data.value.status]">
                    {{ humanize(presence.data.value.status) }}
                  </span>
                  <div class="small">
                    <div>Since {{ formatDateTime(presence.data.value.since) }}</div>
                    <div v-if="presence.data.value.until">Until {{ formatDateTime(presence.data.value.until) }}</div>
                  </div>
                </div>
                <div class="small">Basis: {{ presence.data.value.basis }}</div>
                <p class="small text-secondary mt-3 mb-0">
                  Presence comes only from real calendar busy blocks and activity your own device reports.
                  It cannot be set from here, and nothing sends a heartbeat.
                </p>
              </div>
            </StateBlock>
          </div>
        </div>

        <div class="col-lg-8">
          <div class="card h-100">
            <div class="card-header"><h3 class="card-title">Compliance</h3></div>
            <StateBlock :loading="compliance.loading.value && !compliance.data.value" :error="compliance.error.value" @retry="compliance.reload()">
              <div v-if="compliance.data.value" class="card-body">
                <div class="row g-3 small">
                  <div class="col-md-6">
                    <div class="fw-semibold mb-1">AI policy still unknown</div>
                    <div v-if="!compliance.data.value.unknown_ai_policy.length" class="text-secondary">None.</div>
                    <div v-for="u in compliance.data.value.unknown_ai_policy" :key="u.workload_id" class="text-red">
                      {{ u.company }} &middot; {{ u.role }}
                    </div>
                  </div>
                  <div class="col-md-6">
                    <div class="fw-semibold mb-1">EU working time</div>
                    <div>
                      {{ formatNumber(compliance.data.value.eu_working_time.average_weekly_hours) }} h/week average over
                      {{ compliance.data.value.eu_working_time.reference_weeks }} weeks
                      (limit {{ compliance.data.value.eu_working_time.limit_hours }})
                      <span v-if="compliance.data.value.eu_working_time.warning" class="badge bg-red-lt ms-1">Over</span>
                    </div>
                    <div class="text-secondary">
                      {{ compliance.data.value.eu_working_time.eu_workload_ids.length }}
                      EU {{ compliance.data.value.eu_working_time.eu_workload_ids.length === 1 ? 'engagement' : 'engagements' }}
                    </div>
                  </div>
                  <div class="col-md-6">
                    <div class="fw-semibold mb-1">402(g) deferrals {{ compliance.data.value.retirement_deferrals.year }}</div>
                    <div>
                      {{ compliance.data.value.retirement_deferrals.total_ytd.toLocaleString() }}
                      <span v-if="compliance.data.value.retirement_deferrals.limit !== null">
                        of {{ compliance.data.value.retirement_deferrals.limit.toLocaleString() }}
                      </span>
                      <span class="badge ms-1" :class="complianceLevelBadge[compliance.data.value.retirement_deferrals.level]">
                        {{ humanize(compliance.data.value.retirement_deferrals.level) }}
                      </span>
                    </div>
                  </div>
                  <div class="col-md-6">
                    <div class="fw-semibold mb-1">Subcontracting share</div>
                    <div v-if="!compliance.data.value.subcontracting.length" class="text-secondary">No GovCon engagements.</div>
                    <div v-for="s in compliance.data.value.subcontracting" :key="s.workload_id">
                      {{ s.company }}: {{ s.percent === null ? 'unknown' : `${s.percent}%` }}
                      <span class="badge ms-1" :class="complianceLevelBadge[s.level]">{{ humanize(s.level) }}</span>
                    </div>
                  </div>
                  <div v-if="compliance.data.value.sam_registrations.length" class="col-12">
                    <div class="fw-semibold mb-1">SAM registration</div>
                    <div v-for="s in compliance.data.value.sam_registrations" :key="s.llc_profile_id">
                      {{ s.entity_name }} expires {{ formatDate(s.sam_expiration_date) }}
                      <span class="badge ms-1" :class="s.alert ? 'bg-red-lt' : 'bg-green-lt'">{{ s.days_left }} days</span>
                    </div>
                  </div>
                </div>
              </div>
            </StateBlock>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header flex-wrap gap-2">
          <h3 class="card-title me-auto">Time ledger</h3>
          <select v-model="filters.workload_id" class="form-select form-select-sm w-auto" style="max-width: 16rem" aria-label="Workload">
            <option value="">All workloads</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
          </select>
          <input v-model="filters.from" type="date" class="form-control form-control-sm w-auto" aria-label="From" />
          <input v-model="filters.to" type="date" class="form-control form-control-sm w-auto" aria-label="To" />
          <button
            type="button"
            class="btn btn-sm"
            :disabled="!filters.workload_id || sheetAction.busy.value"
            :title="filters.workload_id ? '' : 'Choose one workload to export its timesheet'"
            @click="exportTimesheet"
          >Timesheet</button>
          <button type="button" class="btn btn-sm btn-primary" @click="adding = true">Log time</button>
        </div>
        <div v-if="sheetAction.error.value" class="alert alert-danger m-3">{{ sheetAction.error.value }}</div>
        <StateBlock
          :loading="entries.loading.value && !entries.data.value"
          :error="entries.error.value"
          :empty="rows.length === 0"
          empty-title="No time recorded in this range"
          empty-text="Log time worked; billable hours can never overlap across engagements."
          @retry="entries.reload()"
        >
          <div class="table-responsive">
            <table class="table table-vcenter card-table table-sm">
              <thead>
                <tr>
                  <th>Workload</th>
                  <th>Start</th>
                  <th>End</th>
                  <th class="text-end">Hours</th>
                  <th>Billable</th>
                  <th>Certified</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="e in rows" :key="e.id">
                  <td>{{ company(e.workload_id) }}</td>
                  <td class="text-nowrap">{{ formatDateTime(e.started_at) }}</td>
                  <td class="text-nowrap">{{ formatDateTime(e.ended_at) }}</td>
                  <td class="text-end">{{ formatNumber(e.hours, 2) }}</td>
                  <td><span class="badge" :class="e.billable ? 'bg-blue-lt' : 'bg-secondary-lt'">{{ e.billable ? 'Billable' : 'No' }}</span></td>
                  <td>{{ e.certified ? 'Yes' : '—' }}</td>
                  <td class="small text-secondary">{{ e.description ?? '' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="card-footer d-flex gap-4 small">
            <span>Total <strong>{{ formatNumber(entries.data.value?.total_hours ?? 0, 2) }} h</strong></span>
            <span>Billable <strong>{{ formatNumber(billableHours, 2) }} h</strong></span>
          </div>
        </StateBlock>
      </div>
    </div>
  </div>

  <ModalDialog v-if="adding" title="Log time" @close="adding = false">
    <form id="time-form" @submit.prevent="addEntry">
      <div class="mb-3">
        <label class="form-label" for="te-wl">Workload</label>
        <select id="te-wl" v-model="entry.workload_id" class="form-select" required>
          <option value="" disabled>Choose a workload</option>
          <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
        </select>
      </div>
      <div class="row g-3 mb-3">
        <div class="col-6">
          <label class="form-label" for="te-start">Start</label>
          <input id="te-start" v-model="entry.started_at" type="datetime-local" class="form-control" required />
        </div>
        <div class="col-6">
          <label class="form-label" for="te-end">End</label>
          <input id="te-end" v-model="entry.ended_at" type="datetime-local" class="form-control" required />
        </div>
      </div>
      <div class="row g-3 mb-3">
        <div class="col-6">
          <label class="form-label" for="te-bill">Billable</label>
          <select id="te-bill" v-model="entry.billable" class="form-select">
            <option value="default">Policy default</option>
            <option value="yes">Yes</option>
            <option value="no">No</option>
          </select>
        </div>
        <div class="col-6 d-flex align-items-end">
          <label class="form-check mb-2"><input v-model="entry.certified" type="checkbox" class="form-check-input" /><span class="form-check-label">Certified to the payer</span></label>
        </div>
      </div>
      <div class="mb-1">
        <label class="form-label" for="te-desc">Description</label>
        <input id="te-desc" v-model="entry.description" class="form-control" />
      </div>
      <div v-if="addAction.error.value" class="alert alert-danger mt-3 mb-0">{{ addAction.error.value }}</div>
    </form>
    <template #footer>
      <button type="button" class="btn" @click="adding = false">Cancel</button>
      <button type="submit" form="time-form" class="btn btn-primary" :disabled="entryInvalid || addAction.busy.value">Save</button>
    </template>
  </ModalDialog>

  <ModalDialog v-if="timesheet" :title="`Timesheet: ${timesheet.company}`" size="lg" @close="timesheet = null">
    <p class="small text-secondary">
      Certified hours from {{ formatDateTime(timesheet.period_from) }} to {{ formatDateTime(timesheet.period_to) }}.
      No certified hour overlaps billable time on another engagement.
    </p>
    <div v-if="!timesheet.entries.length" class="text-secondary">No certified hours in this range.</div>
    <table v-else class="table table-sm">
      <thead><tr><th>Start</th><th>End</th><th class="text-end">Hours</th><th>Description</th></tr></thead>
      <tbody>
        <tr v-for="e in timesheet.entries" :key="e.id">
          <td>{{ formatDateTime(e.started_at) }}</td>
          <td>{{ formatDateTime(e.ended_at) }}</td>
          <td class="text-end">{{ formatNumber(e.hours, 2) }}</td>
          <td>{{ e.description ?? '' }}</td>
        </tr>
      </tbody>
    </table>
    <div class="fw-semibold">Total {{ formatNumber(timesheet.total_hours, 2) }} h</div>
  </ModalDialog>
</template>
