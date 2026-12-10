<script setup lang="ts">
// Applications and their drafts. Chimera drafts; the user submits on the
// employer's site and then records it here with an explicit confirmation.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import type { ApplicationStatus, ApplicationSummary, DraftQueued } from '../api/types'
import { APPLICATION_STATUSES } from '../api/types'
import DraftDocument from '../components/DraftDocument.vue'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import SubmissionConfirmForm from '../components/SubmissionConfirmForm.vue'
import { applicationStatusBadge, formatDateTime, humanize, relativeTime } from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'

const route = useRoute()
const router = useRouter()

const workloadFilter = ref('')
const statusFilter = ref<ApplicationStatus | ''>('')

const workloads = useAsync(() => api.listWorkloads())
const applications = useAsync(() =>
  api.listApplications({
    workload_id: workloadFilter.value || undefined,
    status: statusFilter.value || undefined,
    limit: 500,
  }),
)
watch([workloadFilter, statusFilter], () => void applications.reload())

const workloadLabel = (id: string): string => {
  const w = (workloads.data.value ?? []).find((x) => x.id === id)
  return w ? `${w.company} · ${w.role}` : 'Unknown workload'
}

const items = computed<ApplicationSummary[]>(() => applications.data.value ?? [])

// The open application lives in the URL (?id=), so it can be linked to.
const selectedId = computed(() => (typeof route.query.id === 'string' ? route.query.id : null))
function select(id: string | null): void {
  void router.replace({ query: { ...route.query, id: id ?? undefined } })
}
watch(items, (list) => {
  if (!selectedId.value && list[0]) select(list[0].id)
})

const detail = useAsync(
  () => (selectedId.value ? api.getApplication(selectedId.value) : Promise.resolve(null)),
)
watch(selectedId, () => {
  detail.data.value = null
  recording.value = false
  void detail.reload()
})

const recording = ref(false)
async function onRecorded(): Promise<void> {
  await Promise.all([applications.reload(), detail.reload()])
}

// --- request a draft ----------------------------------------------------------
const requesting = ref(false)
const opportunities = useAsync(() => api.listOpportunities({ limit: 500 }), { immediate: false })
const draftable = computed(() =>
  (opportunities.data.value ?? []).filter((o) => o.status !== 'DISCARDED'),
)
const opportunityId = ref('')
const draftWorkloadId = ref('')
const draft = useAction()
const queued = ref<(DraftQueued & { label: string }) | null>(null)

function openRequest(): void {
  requesting.value = true
  draft.error.value = null
  if (!opportunities.data.value) void opportunities.reload()
}

async function requestDraft(): Promise<void> {
  if (!opportunityId.value || !draftWorkloadId.value) return
  let result: DraftQueued | null = null
  const ok = await draft.run(async () => {
    result = await api.requestDraft({ workload_id: draftWorkloadId.value, opportunity_id: opportunityId.value })
  })
  if (ok && result) {
    const o = draftable.value.find((x) => x.id === opportunityId.value)
    queued.value = { ...(result as DraftQueued), label: o?.title ?? opportunityId.value }
    opportunityId.value = ''
    requesting.value = false
  }
}
</script>

<template>
  <div class="page-header d-print-none">
    <div class="container-xl">
      <div class="row g-2 align-items-center">
        <div class="col">
          <h2 class="page-title">Applications</h2>
          <div class="text-secondary mt-1">Drafts grounded in your verified history. You review and submit them yourself.</div>
        </div>
        <div class="col-auto d-flex flex-wrap gap-2 align-items-center">
          <select v-model="workloadFilter" class="form-select form-select-sm w-auto" style="max-width: 18rem" aria-label="Workload">
            <option value="">All workloads</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
          </select>
          <select v-model="statusFilter" class="form-select form-select-sm w-auto" aria-label="Status">
            <option value="">Any status</option>
            <option v-for="s in APPLICATION_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
          </select>
          <button type="button" class="btn btn-sm" :disabled="applications.loading.value" @click="applications.reload()">Refresh</button>
          <button type="button" class="btn btn-sm btn-primary" @click="openRequest">Request a draft</button>
        </div>
      </div>
    </div>
  </div>

  <div class="page-body">
    <div class="container-xl">
      <div class="alert alert-info" role="note">
        <div class="alert-title">Chimera never submits an application.</div>
        It drafts the resume and cover letter. You submit on the employer&rsquo;s site yourself, then
        record it here. An application cannot be marked submitted without your confirmation.
      </div>
      <div v-if="queued" class="alert alert-success alert-dismissible" role="status">
        Draft queued for <strong>{{ queued.label }}</strong>. The worker drafts it in the background; it
        appears in this list when ready.
        <button type="button" class="btn-close" aria-label="Dismiss" @click="queued = null"></button>
      </div>

      <div class="row g-3">
        <div class="col-lg-5">
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">Applications <span class="text-secondary fw-normal">({{ items.length }})</span></h3>
            </div>
            <StateBlock
              :loading="applications.loading.value && !applications.data.value"
              :error="applications.error.value"
              :empty="items.length === 0"
              empty-title="No applications"
              :empty-text="workloadFilter || statusFilter ? 'None match these filters.' : 'Request a draft to start one.'"
              @retry="applications.reload()"
            >
              <div class="list-group list-group-flush">
                <div
                  v-for="a in items"
                  :key="a.id"
                  class="list-group-item queue-item"
                  :class="{ active: a.id === selectedId }"
                  role="button"
                  tabindex="0"
                  @click="select(a.id)"
                  @keydown.enter="select(a.id)"
                >
                  <div class="d-flex align-items-center gap-2">
                    <span class="badge" :class="applicationStatusBadge[a.status]">{{ humanize(a.status) }}</span>
                    <strong class="text-truncate">{{ workloadLabel(a.workload_id) }}</strong>
                    <span class="ms-auto text-secondary small text-nowrap">{{ relativeTime(a.created_at) }}</span>
                  </div>
                  <div class="small mt-1 text-secondary">
                    <span v-if="a.status === 'SUBMITTED'">Submitted by you {{ formatDateTime(a.submitted_at) }}</span>
                    <span v-else-if="a.has_draft">Draft ready to read</span>
                    <span v-else>No draft yet</span>
                  </div>
                </div>
              </div>
            </StateBlock>
          </div>
        </div>

        <div class="col-lg-7">
          <div v-if="!selectedId" class="card">
            <div class="card-body text-secondary">Select an application to read its draft.</div>
          </div>
          <div v-else class="card">
            <StateBlock :loading="detail.loading.value && !detail.data.value" :error="detail.error.value" @retry="detail.reload()">
              <template v-if="detail.data.value">
                <div class="card-header">
                  <div class="min-w-0">
                    <h3 class="card-title text-truncate">{{ workloadLabel(detail.data.value.workload_id) }}</h3>
                    <div class="text-secondary small mono">{{ detail.data.value.id }}</div>
                  </div>
                  <div class="card-actions d-flex align-items-center gap-2">
                    <span class="badge" :class="applicationStatusBadge[detail.data.value.status]">{{ humanize(detail.data.value.status) }}</span>
                    <button
                      v-if="detail.data.value.status !== 'SUBMITTED'"
                      type="button"
                      class="btn btn-sm btn-primary"
                      data-test="record-submission"
                      @click="recording = true"
                    >Record my submission</button>
                  </div>
                </div>
                <div class="card-body border-bottom">
                  <dl class="row mb-0 small">
                    <dt class="col-sm-3">Created</dt>
                    <dd class="col-sm-9">{{ formatDateTime(detail.data.value.created_at) }}</dd>
                    <dt class="col-sm-3">Submitted</dt>
                    <dd class="col-sm-9">
                      <template v-if="detail.data.value.submitted_at">
                        {{ formatDateTime(detail.data.value.submitted_at) }}
                        <span v-if="detail.data.value.user_verified_submission" class="text-secondary">&middot; confirmed by you</span>
                      </template>
                      <span v-else class="text-secondary">Not yet. Chimera never submits; you do, then record it.</span>
                    </dd>
                    <dt class="col-sm-3">Format</dt>
                    <dd class="col-sm-9">{{ detail.data.value.regional_format ?? '—' }}</dd>
                    <dt class="col-sm-3">Where to apply</dt>
                    <dd class="col-sm-9">
                      <a
                        v-if="detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url"
                        :href="(detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url) as string"
                        target="_blank"
                        rel="noopener noreferrer"
                      >{{ detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url }}</a>
                      <span v-else class="text-secondary">—</span>
                    </dd>
                    <template v-if="detail.data.value.draft_content?.opportunity?.title">
                      <dt class="col-sm-3">Opportunity</dt>
                      <dd class="col-sm-9">
                        {{ detail.data.value.draft_content.opportunity.title }}<span v-if="detail.data.value.draft_content.opportunity.organization"> &middot; {{ detail.data.value.draft_content.opportunity.organization }}</span>
                      </dd>
                    </template>
                    <template v-if="detail.data.value.notes">
                      <dt class="col-sm-3">Notes</dt>
                      <dd class="col-sm-9 text-pre">{{ detail.data.value.notes }}</dd>
                    </template>
                  </dl>
                </div>
                <DraftDocument v-if="detail.data.value.draft_content" :key="detail.data.value.id" :draft="detail.data.value.draft_content" />
                <div v-else class="card-body text-secondary">
                  No draft yet. The worker is still drafting it, or the draft was refused for an unsupported claim.
                </div>
              </template>
            </StateBlock>
          </div>
        </div>
      </div>
    </div>
  </div>

  <ModalDialog v-if="recording && detail.data.value" title="Record that you submitted" @close="recording = false">
    <p class="text-secondary small">
      Use this only after you submitted the application yourself on the employer&rsquo;s site. It records
      the fact; it does not send anything to the employer.
    </p>
    <SubmissionConfirmForm :initial-id="detail.data.value.id" lock-id @recorded="onRecorded" />
  </ModalDialog>

  <ModalDialog v-if="requesting" title="Request a draft" @close="requesting = false">
    <StateBlock
      :loading="(opportunities.loading.value || workloads.loading.value) && !(opportunities.data.value && workloads.data.value)"
      :error="opportunities.error.value ?? workloads.error.value"
      @retry="opportunities.reload(); workloads.reload()"
    >
      <form id="draft-request" @submit.prevent="requestDraft">
        <div class="mb-3">
          <label class="form-label" for="draft-opp">Opportunity</label>
          <select id="draft-opp" v-model="opportunityId" class="form-select">
            <option value="" disabled>Choose an opportunity</option>
            <option v-for="o in draftable" :key="o.id" :value="o.id">{{ o.title }} &middot; {{ o.organization ?? 'Unknown' }}</option>
          </select>
          <div v-if="!draftable.length" class="form-text">No open opportunities. Run sourcing first.</div>
        </div>
        <div class="mb-3">
          <label class="form-label" for="draft-wl">Workload</label>
          <select id="draft-wl" v-model="draftWorkloadId" class="form-select">
            <option value="" disabled>Choose the workload it is for</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
          </select>
          <div class="form-text">Convert the opportunity on the Opportunities screen to create one.</div>
        </div>
        <div v-if="draft.error.value" class="alert alert-danger mb-0">{{ draft.error.value }}</div>
      </form>
    </StateBlock>
    <template #footer>
      <button type="button" class="btn" @click="requesting = false">Cancel</button>
      <button type="submit" form="draft-request" class="btn btn-primary" :disabled="!opportunityId || !draftWorkloadId || draft.busy.value">
        Request draft
      </button>
    </template>
  </ModalDialog>
</template>
