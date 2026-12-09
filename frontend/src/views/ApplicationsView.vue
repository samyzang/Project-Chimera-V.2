<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '../api'
import type { DraftQueued } from '../api/types'
import StateBlock from '../components/StateBlock.vue'
import SubmissionConfirmForm from '../components/SubmissionConfirmForm.vue'
import { formatDateTime } from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'

const opportunities = useAsync(() => api.listOpportunities({ limit: 500 }))
const workloads = useAsync(() => api.listWorkloads())

const draftable = computed(() =>
  (opportunities.data.value ?? []).filter((o) => o.status !== 'DISCARDED'),
)
const opportunityId = ref('')
const workloadId = ref('')
const draft = useAction()
const requested = ref<(DraftQueued & { at: string; label: string })[]>([])

async function requestDraft(): Promise<void> {
  if (!opportunityId.value || !workloadId.value) return
  let queued: DraftQueued | null = null
  const ok = await draft.run(async () => {
    queued = await api.requestDraft({ workload_id: workloadId.value, opportunity_id: opportunityId.value })
  })
  if (ok && queued) {
    const o = draftable.value.find((x) => x.id === opportunityId.value)
    requested.value.unshift({ ...(queued as DraftQueued), at: new Date().toISOString(), label: o?.title ?? opportunityId.value })
    opportunityId.value = ''
  }
}
</script>

<template>
  <div class="page-header d-print-none">
    <div class="container-xl">
      <h2 class="page-title">Applications</h2>
      <div class="text-secondary mt-1">Drafts grounded in your verified history. You review and submit them yourself.</div>
    </div>
  </div>

  <div class="page-body">
    <div class="container-xl">
      <div class="alert alert-info" role="note">
        <div class="alert-title">Chimera never submits an application.</div>
        It drafts the resume and cover letter. You submit on the employer&rsquo;s site yourself, then
        record it here. An application cannot be marked submitted without your confirmation.
      </div>

      <div class="row g-3">
        <div class="col-lg-6">
          <div class="card">
            <div class="card-header"><h3 class="card-title">Request a draft</h3></div>
            <div class="card-body">
              <StateBlock
                :loading="(opportunities.loading.value || workloads.loading.value) && !(opportunities.data.value && workloads.data.value)"
                :error="opportunities.error.value ?? workloads.error.value"
                @retry="opportunities.reload(); workloads.reload()"
              >
                <form @submit.prevent="requestDraft">
                  <div class="mb-3">
                    <label class="form-label" for="draft-opp">Opportunity</label>
                    <select id="draft-opp" v-model="opportunityId" class="form-select">
                      <option value="" disabled>Choose an opportunity</option>
                      <option v-for="o in draftable" :key="o.id" :value="o.id">
                        {{ o.title }} &middot; {{ o.organization ?? 'Unknown' }}
                      </option>
                    </select>
                    <div v-if="!draftable.length" class="form-text">No open opportunities. Run sourcing first.</div>
                  </div>
                  <div class="mb-3">
                    <label class="form-label" for="draft-wl">Workload</label>
                    <select id="draft-wl" v-model="workloadId" class="form-select">
                      <option value="" disabled>Choose the workload it is for</option>
                      <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">
                        {{ w.company }} &middot; {{ w.role }}
                      </option>
                    </select>
                    <div class="form-text">Convert the opportunity on the Opportunities screen to create one.</div>
                  </div>
                  <div v-if="draft.error.value" class="alert alert-danger">{{ draft.error.value }}</div>
                  <button type="submit" class="btn btn-primary" :disabled="!opportunityId || !workloadId || draft.busy.value">
                    Request draft
                  </button>
                </form>
              </StateBlock>
            </div>
            <div v-if="requested.length" class="list-group list-group-flush border-top">
              <div v-for="r in requested" :key="r.at" class="list-group-item small">
                <div><strong>Draft queued</strong> for {{ r.label }}</div>
                <div class="text-secondary">{{ formatDateTime(r.at) }} &middot; the worker drafts it in the background.</div>
              </div>
            </div>
          </div>

          <div class="card mt-3">
            <div class="card-header"><h3 class="card-title">Viewing drafts</h3></div>
            <div class="card-body text-secondary small">
              The API has no endpoint to list or read applications yet, so drafts cannot be shown here.
              The worker writes each draft to the application output directory
              (<code>CHIMERA_APPLICATION_OUTPUT_DIR</code>, default <code>workspaces/applications/</code>)
              in a folder named after the application id: <code>resume.md</code>,
              <code>cover_letter.md</code> and <code>.docx</code> versions.
            </div>
          </div>
        </div>

        <div class="col-lg-6">
          <div class="card">
            <div class="card-header"><h3 class="card-title">Record that you submitted</h3></div>
            <div class="card-body">
              <p class="text-secondary small">
                Use this only after you submitted the application yourself. It records the fact; it
                does not send anything to the employer.
              </p>
              <SubmissionConfirmForm />
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
