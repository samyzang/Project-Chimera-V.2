<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import type { DryRunReport, SwarmVersion } from '../api/types'
import MermaidDiagram from '../components/MermaidDiagram.vue'
import ModalDialog from '../components/ModalDialog.vue'
import StateBlock from '../components/StateBlock.vue'
import { formatDateTime } from '../lib/format'
import { useAction, useAsync } from '../lib/useAsync'

const route = useRoute()
const router = useRouter()
const workloads = useAsync(() => api.listWorkloads())
const workloadId = ref(typeof route.query.workload === 'string' ? route.query.workload : '')

watch(workloads.data, (list) => {
  if (!workloadId.value && list?.length) workloadId.value = list[0]?.id ?? ''
})

const versions = useAsync(
  () => (workloadId.value ? api.listSwarmVersions(workloadId.value) : Promise.resolve([] as SwarmVersion[])),
  { immediate: false },
)
const selectedId = ref<string | null>(null)
watch(
  workloadId,
  (id) => {
    selectedId.value = null
    void router.replace({ query: id ? { workload: id } : {} })
    void versions.reload()
  },
  { immediate: true },
)
watch(versions.data, (list) => {
  if (!list?.some((v) => v.id === selectedId.value)) selectedId.value = list?.[0]?.id ?? null
})
const selected = computed(() => versions.data.value?.find((v) => v.id === selectedId.value) ?? null)

function dryRunOk(report: DryRunReport | null): boolean {
  return report !== null && report.errors.length === 0 && report.uncovered.length === 0
}

const confirmApprove = ref(false)
const approve = useAction()
async function doApprove(): Promise<void> {
  const v = selected.value
  if (!v) return
  const ok = await approve.run(() => api.approveSwarmVersion(v.id))
  confirmApprove.value = false
  if (ok) await versions.reload()
}

const recompile = useAction()
const recompileJob = ref<string | null>(null)
async function doRecompile(): Promise<void> {
  if (!workloadId.value) return
  recompileJob.value = null
  await recompile.run(async () => {
    recompileJob.value = (await api.recompileSwarm(workloadId.value)).job_id
  })
}
</script>

<template>
  <div class="page-header d-print-none">
    <div class="container-xl">
      <div class="row g-2 align-items-center">
        <div class="col">
          <h2 class="page-title">Swarm designs</h2>
          <div class="text-secondary mt-1">
            Every path ends in your review. Custom designs run only after their dry run passes and you approve them.
          </div>
        </div>
        <div class="col-auto d-flex gap-2">
          <select v-model="workloadId" class="form-select form-select-sm w-auto" style="max-width: 18rem" aria-label="Workload">
            <option value="" disabled>Choose a workload</option>
            <option v-for="w in workloads.data.value ?? []" :key="w.id" :value="w.id">{{ w.company }} &middot; {{ w.role }}</option>
          </select>
          <button type="button" class="btn btn-sm" :disabled="!workloadId || recompile.busy.value" @click="doRecompile">
            Recompile
          </button>
        </div>
      </div>
    </div>
  </div>

  <div class="page-body">
    <div class="container-xl">
      <div v-if="recompileJob" class="alert alert-info alert-dismissible" role="status">
        Recompile queued (job <span class="mono">{{ recompileJob }}</span>). The new version appears here when the worker finishes.
        <button type="button" class="btn-close" aria-label="Dismiss" @click="recompileJob = null"></button>
      </div>
      <div v-if="recompile.error.value" class="alert alert-danger">{{ recompile.error.value }}</div>
      <div v-if="approve.error.value" class="alert alert-danger">{{ approve.error.value }}</div>

      <StateBlock
        :loading="workloads.loading.value && !workloads.data.value"
        :error="workloads.error.value"
        :empty="(workloads.data.value ?? []).length === 0"
        empty-title="No workloads"
        empty-text="A swarm is built for each engagement once it exists."
        @retry="workloads.reload()"
      >
        <div class="row g-3">
          <div class="col-lg-3">
            <div class="card">
              <div class="card-header"><h3 class="card-title">Versions</h3></div>
              <StateBlock
                :loading="versions.loading.value"
                :error="versions.error.value"
                :empty="(versions.data.value ?? []).length === 0"
                empty-title="No swarm yet"
                empty-text="Recompile to have the Meta-Agent design one."
                @retry="versions.reload()"
              >
                <div class="list-group list-group-flush">
                  <a
                    v-for="v in versions.data.value ?? []"
                    :key="v.id"
                    href="#"
                    class="list-group-item list-group-item-action"
                    :class="{ active: v.id === selectedId }"
                    @click.prevent="selectedId = v.id"
                  >
                    <div class="d-flex align-items-center gap-2">
                      <strong>v{{ v.version }}</strong>
                      <span v-if="v.is_active" class="badge bg-green-lt">Active</span>
                      <span v-if="!v.blueprint_approved" class="badge bg-yellow-lt">Needs approval</span>
                    </div>
                    <div class="small text-secondary">{{ v.template_id ? `Template ${v.template_id}` : 'Custom design' }}</div>
                    <div class="small text-secondary">{{ formatDateTime(v.created_at) }}</div>
                  </a>
                </div>
              </StateBlock>
            </div>
          </div>

          <div class="col-lg-9">
            <div v-if="selected" class="card">
              <div class="card-header">
                <h3 class="card-title">
                  Version {{ selected.version }}
                  <span class="text-secondary fw-normal">
                    &middot; {{ selected.template_id ? `template ${selected.template_id} v${selected.template_version ?? '?'}` : 'custom design' }}
                  </span>
                </h3>
                <div class="card-actions">
                  <span v-if="selected.is_active && selected.blueprint_approved" class="badge bg-green-lt">Approved and active</span>
                  <button
                    v-else
                    type="button"
                    class="btn btn-sm btn-primary"
                    :disabled="!dryRunOk(selected.dry_run) || approve.busy.value"
                    :title="dryRunOk(selected.dry_run) ? '' : 'Only a design that passed its dry run can be approved'"
                    @click="confirmApprove = true"
                  >
                    {{ selected.blueprint_approved ? 'Make active' : 'Approve and activate' }}
                  </button>
                </div>
              </div>
              <div class="card-body border-bottom">
                <h4 class="mb-2">Dry run</h4>
                <div v-if="!selected.dry_run" class="text-red">No dry run on record. This design cannot be approved.</div>
                <template v-else>
                  <div class="d-flex flex-wrap gap-3 small mb-2">
                    <span class="badge" :class="dryRunOk(selected.dry_run) ? 'bg-green-lt' : 'bg-red-lt'">
                      {{ dryRunOk(selected.dry_run) ? 'Passed' : 'Failed' }}
                    </span>
                    <span>{{ selected.dry_run.scenarios }} scenarios</span>
                    <span>{{ selected.dry_run.covered.length }} edges covered</span>
                    <span :class="selected.dry_run.uncovered.length ? 'text-red' : 'text-secondary'">
                      {{ selected.dry_run.uncovered.length }} uncovered
                    </span>
                    <span :class="selected.dry_run.errors.length ? 'text-red' : 'text-secondary'">
                      {{ selected.dry_run.errors.length }} errors
                    </span>
                  </div>
                  <ul v-if="selected.dry_run.errors.length" class="small text-red mb-2">
                    <li v-for="e in selected.dry_run.errors" :key="e">{{ e }}</li>
                  </ul>
                  <div v-if="selected.dry_run.uncovered.length" class="small">
                    <div class="text-secondary">Uncovered edges</div>
                    <div v-for="e in selected.dry_run.uncovered" :key="e" class="mono text-red">{{ e }}</div>
                  </div>
                  <details class="small mt-2">
                    <summary class="text-secondary">Covered edges</summary>
                    <div v-for="e in selected.dry_run.covered" :key="e" class="mono">{{ e }}</div>
                  </details>
                </template>
              </div>
              <div class="card-body">
                <h4 class="mb-2">Graph</h4>
                <p class="small text-secondary mb-2">
                  Hexagons are human approval steps; double-bordered boxes are tools; slanted boxes read untrusted input.
                </p>
                <MermaidDiagram :source="selected.mermaid" />
              </div>
            </div>
          </div>
        </div>
      </StateBlock>
    </div>
  </div>

  <ModalDialog v-if="confirmApprove && selected" title="Approve this swarm design?" size="sm" @close="confirmApprove = false">
    <p>
      Version {{ selected.version }} becomes the design new tasks run on. Its drafts still stop at
      your approval before anything is sent.
    </p>
    <template #footer>
      <button type="button" class="btn" @click="confirmApprove = false">Cancel</button>
      <button type="button" class="btn btn-primary" :disabled="approve.busy.value" @click="doApprove">Approve</button>
    </template>
  </ModalDialog>
</template>
