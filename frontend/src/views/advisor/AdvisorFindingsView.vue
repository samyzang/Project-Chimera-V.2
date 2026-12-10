<script setup lang="ts">
// Page pattern: list (filters above a data table; a row expands to the full
// finding). Promote turns a finding into a proposal on the Proposals tab.
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '../../api'
import type { AdvisorFinding, AdvisorProposal, FindingKind } from '../../api/types'
import { FINDING_KINDS } from '../../api/types'
import AdvisorFindingDetail from '../../components/AdvisorFindingDetail.vue'
import AppIcon from '../../components/AppIcon.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import UiNotice from '../../components/UiNotice.vue'
import {
  effortLabel,
  findingKindLabel,
  proposalStatusBadge,
  proposalStatusLabel,
  riskTone,
} from '../../lib/advisor'
import { useAdvisorAction } from '../../lib/advisorStatus'
import { confidenceBar, formatPercent, humanize, relativeTime } from '../../lib/format'
import { useAsync } from '../../lib/useAsync'

const route = useRoute()
const router = useRouter()

type Tri = '' | 'true' | 'false'
const kind = ref<FindingKind | ''>('')
const minConfidence = ref<string>('')
const touchesInvariant = ref<Tri>('')
const promoted = ref<Tri>('')
const search = ref('')
const searchApplied = ref('')

const tri = (v: Tri): boolean | undefined => (v === '' ? undefined : v === 'true')
const findings = useAsync(() =>
  api.listAdvisorFindings({
    kind: kind.value || undefined,
    min_confidence: minConfidence.value ? Number(minConfidence.value) : undefined,
    touches_invariant: tri(touchesInvariant.value),
    promoted: tri(promoted.value),
    q: searchApplied.value || undefined,
  }),
)
watch([kind, minConfidence, touchesInvariant, promoted, searchApplied], () => void findings.reload())
const rows = computed(() => findings.data.value ?? [])
const filtered = computed(
  () => !!(kind.value || minConfidence.value || touchesInvariant.value || promoted.value || searchApplied.value),
)
function clearFilters(): void {
  kind.value = ''
  minConfidence.value = ''
  touchesInvariant.value = ''
  promoted.value = ''
  search.value = ''
  searchApplied.value = ''
}

const expanded = ref<string | null>(null)

// A finding opened from a citation in the chat (?finding=<id>).
const citedId = computed(() => (typeof route.query.finding === 'string' ? route.query.finding : null))
const cited = useAsync(async () => (citedId.value ? api.getAdvisorFinding(citedId.value) : null), { immediate: false })
watch(citedId, (id) => (id ? void cited.reload() : (cited.data.value = null)), { immediate: true })
function closeCited(): void {
  void router.replace({ query: {} })
}

// --- promote --------------------------------------------------------------------
const promoting = ref<AdvisorFinding | null>(null)
const promote = useAdvisorAction()
const notice = ref<{ title: string; proposal: AdvisorProposal; existed: boolean } | null>(null)

function openPromote(f: AdvisorFinding): void {
  promote.error.value = null
  promoting.value = f
}

async function confirmPromote(name: string): Promise<void> {
  const f = promoting.value
  if (!f) return
  let proposal: AdvisorProposal | null = null
  const ok = await promote.run(async () => {
    proposal = await api.promoteFinding(f.id, name)
  })
  if (!ok || !proposal) return
  promoting.value = null
  notice.value = { title: f.title, proposal, existed: f.proposal_id !== null }
  await findings.reload()
  if (cited.data.value?.id === f.id) await cited.reload()
}
</script>

<template>
  <UiNotice v-if="notice" tone="success" role="status" dismissible @dismiss="notice = null">
    <strong>{{ notice.title }}</strong>
    {{ notice.existed ? 'was already a proposal.' : 'is now a proposal waiting for your decision.' }}
    <RouterLink :to="{ path: '/advisor', query: { proposal: notice.proposal.id } }">Open the proposal</RouterLink>
  </UiNotice>

  <section v-if="citedId" class="panel glass-panel mb-4" aria-labelledby="cited-title" data-test="cited-finding">
    <div class="panel-header">
      <div class="min-w-0">
        <div class="text-xs text-muted">Cited by the advisor</div>
        <h2 id="cited-title" class="panel-title">{{ cited.data.value?.title ?? 'Finding' }}</h2>
      </div>
      <div class="panel-actions d-flex gap-2">
        <template v-if="cited.data.value">
          <RouterLink
            v-if="cited.data.value.proposal_id"
            :to="{ path: '/advisor', query: { proposal: cited.data.value.proposal_id } }"
            class="btn btn-sm btn-secondary"
          >Open the proposal</RouterLink>
          <button v-else type="button" class="btn btn-sm btn-primary" @click="openPromote(cited.data.value)">Promote&hellip;</button>
        </template>
        <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Close the cited finding" @click="closeCited">
          <AppIcon name="close" :size="18" />
        </button>
      </div>
    </div>
    <StateBlock :source="cited" :rows="4">
      <div v-if="cited.data.value?.touches_invariant" class="band tone-danger">
        <span class="pill solid tone-danger">Touches invariant</span>
        <span class="mono text-xs ms-2">{{ cited.data.value.invariant_refs.join(', ') }}</span>
      </div>
      <AdvisorFindingDetail v-if="cited.data.value" :finding="cited.data.value" />
    </StateBlock>
  </section>

  <div class="panel glass-panel">
    <div class="panel-header advisor-filters">
      <h2 class="panel-title">Findings <span class="count-label">({{ rows.length }})</span></h2>
      <div class="panel-actions d-flex flex-wrap gap-2 align-items-end">
        <div>
          <label class="field-label" for="finding-kind">Kind</label>
          <select id="finding-kind" v-model="kind" class="select input-sm w-auto">
            <option value="">Any kind</option>
            <option v-for="k in FINDING_KINDS" :key="k" :value="k">{{ findingKindLabel[k] }}</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="finding-confidence">Confidence</label>
          <select id="finding-confidence" v-model="minConfidence" class="select input-sm w-auto">
            <option value="">Any</option>
            <option value="0.5">50% or more</option>
            <option value="0.7">70% or more</option>
            <option value="0.9">90% or more</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="finding-invariant">Invariants</label>
          <select id="finding-invariant" v-model="touchesInvariant" class="select input-sm w-auto">
            <option value="">Either</option>
            <option value="true">Touches an invariant</option>
            <option value="false">Touches none</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="finding-promoted">Proposal</label>
          <select id="finding-promoted" v-model="promoted" class="select input-sm w-auto">
            <option value="">Either</option>
            <option value="false">Not promoted</option>
            <option value="true">Promoted</option>
          </select>
        </div>
        <form class="d-flex gap-2 align-items-end" role="search" @submit.prevent="searchApplied = search.trim()">
          <div>
            <label class="field-label" for="finding-search">Search</label>
            <input id="finding-search" v-model="search" type="search" class="input input-sm" maxlength="200" />
          </div>
          <button type="submit" class="btn btn-sm btn-secondary">Search</button>
        </form>
        <button
          type="button"
          class="btn btn-secondary btn-sm btn-icon"
          aria-label="Refresh findings"
          :disabled="findings.loading.value"
          @click="findings.reload()"
        >
          <AppIcon name="refresh" :size="18" />
        </button>
      </div>
    </div>
    <StateBlock
      :source="findings"
      :empty="rows.length === 0"
      empty-icon="advisor"
      :empty-title="filtered ? 'No findings match these filters' : 'No findings yet'"
      :empty-text="filtered ? 'Loosen a filter to see more.' : 'Findings appear after a research run. Start one under Topics & runs.'"
    >
      <template #empty-action>
        <button v-if="filtered" type="button" class="btn btn-sm btn-secondary mt-2" @click="clearFilters">Clear filters</button>
        <RouterLink v-else to="/advisor/topics" class="btn btn-sm btn-secondary mt-2">Go to Topics &amp; runs</RouterLink>
      </template>
      <div class="panel-sheet table-scroll" tabindex="0" role="region" aria-label="Findings table">
        <table class="data-table" data-test="findings-table">
          <thead>
            <tr>
              <th>Finding</th>
              <th>Kind</th>
              <th>Confidence</th>
              <th>Effort &middot; risk</th>
              <th>Proposal</th>
              <th class="w-1"><span class="visually-hidden">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="f in rows" :key="f.id">
              <tr>
                <td class="cell-main">
                  <div class="fw-semibold">{{ f.title }}</div>
                  <div class="text-secondary small advisor-clamp">{{ f.summary }}</div>
                  <div class="d-flex flex-wrap gap-2 mt-1">
                    <span v-if="f.touches_invariant" class="pill solid tone-danger">Touches invariant</span>
                    <span class="text-xs text-muted">Seen {{ relativeTime(f.last_seen_at) }}<template v-if="f.seen_count > 1"> &middot; {{ f.seen_count }} times</template></span>
                  </div>
                </td>
                <td class="text-nowrap small">{{ findingKindLabel[f.kind] }}</td>
                <td>
                  <span class="d-flex align-items-center gap-2">
                    <span class="meter" aria-hidden="true">
                      <span class="meter-fill d-block" :class="confidenceBar(f.confidence)" :style="{ width: `${Math.round(f.confidence * 100)}%` }"></span>
                    </span>
                    <span class="tabular small fw-medium">{{ formatPercent(f.confidence) }}</span>
                  </span>
                </td>
                <td class="small text-nowrap">
                  {{ effortLabel[f.effort] }} &middot; <span :class="riskTone[f.risk]" class="fw-medium">{{ humanize(f.risk) }} risk</span>
                </td>
                <td>
                  <RouterLink
                    v-if="f.proposal_id && f.proposal_status"
                    :to="{ path: '/advisor', query: { proposal: f.proposal_id } }"
                    class="pill"
                    :class="proposalStatusBadge[f.proposal_status]"
                  >{{ proposalStatusLabel[f.proposal_status] }}</RouterLink>
                  <span v-else class="text-secondary small">Not promoted</span>
                </td>
                <td class="w-1">
                  <div class="btn-group justify-content-end flex-nowrap">
                    <button v-if="!f.proposal_id" type="button" class="btn btn-sm btn-primary" data-test="promote-finding" @click="openPromote(f)">
                      Promote&hellip;
                    </button>
                    <button
                      type="button"
                      class="btn btn-sm btn-quiet"
                      :aria-expanded="expanded === f.id"
                      @click="expanded = expanded === f.id ? null : f.id"
                    >{{ expanded === f.id ? 'Less' : 'More' }}<span class="visually-hidden"> about {{ f.title }}</span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="expanded === f.id">
                <td colspan="6" class="p-0 advisor-expanded">
                  <div v-if="f.touches_invariant" class="band tone-danger">
                    <strong class="band-title">Touches CLAUDE.md invariants</strong>
                    <span class="mono text-xs">{{ f.invariant_refs.join(', ') || 'none named' }}</span>
                  </div>
                  <AdvisorFindingDetail :finding="f" />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <NameConfirmDialog
    v-if="promoting"
    :title="`Promote “${promoting.title}” to a proposal?`"
    confirm-label="Promote to proposal"
    :busy="promote.busy.value"
    :error="promote.error.value"
    name-hint="Recorded as the person who promoted it."
    @close="promoting = null"
    @confirm="confirmPromote"
  >
    <p>
      It joins the Proposals queue for a decision. Promoting changes nothing in Chimera; even an accepted
      proposal is only a brief for you to implement.
    </p>
    <p v-if="promoting.touches_invariant" class="text-danger fw-medium mb-0">
      This finding touches CLAUDE.md invariants ({{ promoting.invariant_refs.join(', ') || 'none named' }}). Accepting
      it later needs an explicit acknowledgement.
    </p>
  </NameConfirmDialog>
</template>
