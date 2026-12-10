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
import AppIcon from '../components/AppIcon.vue'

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
  <header class="page-head">
    <div class="page-head-text">
      <h1 class="page-title">Applications</h1>
      <p class="page-lede">Drafts grounded in your verified history. You review and submit them yourself.</p>
    </div>
    <div class="page-tools">
      <select v-model="workloadFilter" class="select input-sm w-auto" style="max-width: 18rem" aria-label="Workload">
        <option value="">All workloads</option>
        <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
      </select>
      <select v-model="statusFilter" class="select input-sm w-auto" aria-label="Status">
        <option value="">Any status</option>
        <option v-for="s in APPLICATION_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
      </select>
      <button type="button" class="btn btn-sm" :disabled="applications.loading.value" @click="applications.reload()">Refresh</button>
      <button type="button" class="btn btn-sm btn-primary" @click="openRequest">Request a draft</button>
    </div>
  </header>

  <div class="notice tone-info" role="note">
    <AppIcon name="info" class="notice-icon" />
    <div class="notice-content">
      <div class="notice-title">Chimera never submits an application.</div>
      It drafts the resume and cover letter. You submit on the employer&rsquo;s site yourself, then
      record it here. An application cannot be marked submitted without your confirmation.
    </div>
  </div>
  <div v-if="queued" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      Draft queued for <strong>{{ queued.label }}</strong>. The worker drafts it in the background; it
      appears in this list when ready.
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="queued = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="split">
    <div class="split-sticky">
      <div class="panel glass-panel">
        <div class="panel-header">
          <h2 class="panel-title">Applications <span class="count-label">({{ items.length }})</span></h2>
        </div>
        <StateBlock
          :loading="applications.loading.value && !applications.data.value"
          :error="applications.error.value"
          :empty="items.length === 0"
          empty-title="No applications"
          :empty-text="workloadFilter || statusFilter ? 'None match these filters.' : 'Request a draft to start one.'"
          @retry="applications.reload()"
        >
          <ul class="list" aria-label="Applications">
            <li v-for="a in items" :key="a.id">
              <button
                type="button"
                class="list-item"
                :class="{ active: a.id === selectedId }"
                :aria-current="a.id === selectedId ? 'true' : undefined"
                @click="select(a.id)"
              >
                <span class="d-flex align-items-center gap-2">
                  <span class="pill" :class="applicationStatusBadge[a.status]">{{ humanize(a.status) }}</span>
                  <span class="ms-auto text-xs text-muted text-nowrap">{{ relativeTime(a.created_at) }}</span>
                </span>
                <span class="d-block list-item-title text-truncate mt-1">{{ workloadLabel(a.workload_id) }}</span>
                <span class="d-block small text-secondary">
                  <span v-if="a.status === 'SUBMITTED'">Submitted by you {{ formatDateTime(a.submitted_at) }}</span>
                  <span v-else-if="a.has_draft">Draft ready to read</span>
                  <span v-else>No draft yet</span>
                </span>
              </button>
            </li>
          </ul>
        </StateBlock>
      </div>
    </div>

    <div>
      <div v-if="!selectedId" class="panel glass-panel">
        <div class="empty-state">
          <AppIcon name="applications" :size="24" class="empty-state-icon" />
          <p class="empty-state-title">Nothing selected</p>
          <p class="empty-state-text">Select an application to read its draft.</p>
        </div>
      </div>
      <div v-else class="panel glass-panel">
        <StateBlock :loading="detail.loading.value && !detail.data.value" :error="detail.error.value" @retry="detail.reload()">
          <template v-if="detail.data.value">
            <div class="panel-header">
              <div class="min-w-0">
                <h3 class="panel-title text-truncate">{{ workloadLabel(detail.data.value.workload_id) }}</h3>
                <div class="text-secondary small mono">{{ detail.data.value.id }}</div>
              </div>
              <div class="panel-actions d-flex align-items-center gap-2">
                <span class="pill" :class="applicationStatusBadge[detail.data.value.status]">{{ humanize(detail.data.value.status) }}</span>
                <button
                  v-if="detail.data.value.status !== 'SUBMITTED'"
                  type="button"
                  class="btn btn-sm btn-primary"
                  data-test="record-submission"
                  @click="recording = true"
                >Record my submission</button>
              </div>
            </div>
            <div class="panel-body">
              <dl class="dl mb-0 small">
                <dt>Created</dt>
                <dd>{{ formatDateTime(detail.data.value.created_at) }}</dd>
                <dt>Submitted</dt>
                <dd>
                  <template v-if="detail.data.value.submitted_at">
                    {{ formatDateTime(detail.data.value.submitted_at) }}
                    <span v-if="detail.data.value.user_verified_submission" class="text-secondary">&middot; confirmed by you</span>
                  </template>
                  <span v-else class="text-secondary">Not yet. Chimera never submits; you do, then record it.</span>
                </dd>
                <dt>Format</dt>
                <dd>{{ detail.data.value.regional_format ?? '—' }}</dd>
                <dt>Where to apply</dt>
                <dd>
                  <a
                    v-if="detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url"
                    :href="(detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url) as string"
                    target="_blank"
                    rel="noopener noreferrer"
                  >{{ detail.data.value.ats_portal_url ?? detail.data.value.draft_content?.opportunity?.url }}</a>
                  <span v-else class="text-secondary">—</span>
                </dd>
                <template v-if="detail.data.value.draft_content?.opportunity?.title">
                  <dt>Opportunity</dt>
                  <dd>
                    {{ detail.data.value.draft_content.opportunity.title }}<span v-if="detail.data.value.draft_content.opportunity.organization"> &middot; {{ detail.data.value.draft_content.opportunity.organization }}</span>
                  </dd>
                </template>
                <template v-if="detail.data.value.notes">
                  <dt>Notes</dt>
                  <dd class="text-pre">{{ detail.data.value.notes }}</dd>
                </template>
              </dl>
            </div>
            <DraftDocument v-if="detail.data.value.draft_content" :key="detail.data.value.id" :draft="detail.data.value.draft_content" />
            <div v-else class="panel-body text-secondary">
              No draft yet. The worker is still drafting it, or the draft was refused for an unsupported claim.
            </div>
          </template>
        </StateBlock>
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
          <label class="field-label" for="draft-opp">Opportunity</label>
          <select id="draft-opp" v-model="opportunityId" class="select">
            <option value="" disabled>Choose an opportunity</option>
            <option v-for="o in draftable" :key="o.id" :value="o.id">{{ o.title }} &middot; {{ o.organization ?? 'Unknown' }}</option>
          </select>
          <div v-if="!draftable.length" class="field-hint">No open opportunities. Run sourcing first.</div>
        </div>
        <div class="mb-3">
          <label class="field-label" for="draft-wl">Workload</label>
          <select id="draft-wl" v-model="draftWorkloadId" class="select">
            <option value="" disabled>Choose the workload it is for</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
          </select>
          <div class="field-hint">Convert the opportunity on the Opportunities screen to create one.</div>
        </div>
        <div v-if="draft.error.value" class="notice tone-danger mb-0"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ draft.error.value }}</div></div>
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
