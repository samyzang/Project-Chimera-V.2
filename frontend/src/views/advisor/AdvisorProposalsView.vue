<script setup lang="ts">
// Page pattern: split pane (queue on the left, one proposal on the right), as on
// Approvals. One decision at a time, each recorded with the decider's name.
// Accepting records an implementation brief; Chimera never applies anything.
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '../../api'
import type { AdvisorProposal, ProposalDecision, ProposalStatus } from '../../api/types'
import { PROPOSAL_STATUSES } from '../../api/types'
import AdvisorFindingDetail from '../../components/AdvisorFindingDetail.vue'
import AppIcon from '../../components/AppIcon.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import UiNotice from '../../components/UiNotice.vue'
import {
  NEVER_APPLIES,
  acceptBlocker,
  allowedDecisions,
  findingKindLabel,
  localDatePlus,
  proposalStatusBadge,
  proposalStatusLabel,
  snoozeProblem,
  snoozeUntil,
} from '../../lib/advisor'
import { useAdvisorAction } from '../../lib/advisorStatus'
import { confidenceBar, formatDate, formatDateTime, formatPercent, humanize, relativeTime } from '../../lib/format'
import { useAsync } from '../../lib/useAsync'

const route = useRoute()
const router = useRouter()

const statusFilter = ref<ProposalStatus | ''>(typeof route.query.proposal === 'string' ? '' : 'NEW')
const proposals = useAsync(() => api.listAdvisorProposals({ status: statusFilter.value || undefined }))
watch(statusFilter, () => void proposals.reload())

const items = computed<AdvisorProposal[]>(() => proposals.data.value ?? [])

// The proposal on the right. It stays shown after a decision moves it out of the
// filtered list, so its brief can be read straight after accepting.
const current = ref<AdvisorProposal | null>(null)
watch(items, (list) => {
  const fresh = current.value ? list.find((p) => p.id === current.value?.id) : undefined
  if (fresh) current.value = fresh
  else if (!current.value) current.value = list[0] ?? null
})

const wanted = computed(() => (typeof route.query.proposal === 'string' ? route.query.proposal : null))
const linked = useAsync(async () => (wanted.value ? api.getAdvisorProposal(wanted.value) : null), { immediate: false })
watch(
  wanted,
  async (id) => {
    if (!id) return
    await linked.reload()
    if (linked.data.value) current.value = linked.data.value
  },
  { immediate: true },
)

function select(p: AdvisorProposal): void {
  current.value = p
  if (wanted.value) void router.replace({ query: {} })
}

const finding = computed(() => current.value?.finding ?? null)
const decisions = computed(() => (current.value ? allowedDecisions(current.value.status) : []))
const canDecide = computed(() => decisions.value.length > 0)

// --- invariant acknowledgement -------------------------------------------------
const acknowledged = ref(false)
const acceptWhyNot = computed(() => (current.value ? acceptBlocker(current.value, acknowledged.value) : null))

// --- decisions -------------------------------------------------------------------
const DIALOG: Record<ProposalDecision, { verb: string; confirm: string; variant: 'primary' | 'success' | 'danger' }> = {
  ACCEPTED: { verb: 'Accept', confirm: 'Accept and write the brief', variant: 'primary' },
  SNOOZED: { verb: 'Snooze', confirm: 'Snooze proposal', variant: 'primary' },
  DONE: { verb: 'Mark done', confirm: 'Mark proposal done', variant: 'success' },
  REJECTED: { verb: 'Reject', confirm: 'Reject proposal', variant: 'danger' },
}
const dialog = ref<ProposalDecision | null>(null)
const note = ref('')
const snoozeDate = ref(localDatePlus(7))
const decision = useAdvisorAction()
const notice = ref<{ tone: 'success' | 'info'; text: string } | null>(null)
watch(() => current.value?.id, () => {
  acknowledged.value = false
  decision.error.value = null
})

const dialogBlocker = computed(() => {
  if (!current.value || !dialog.value) return null
  if (dialog.value === 'ACCEPTED') return acceptWhyNot.value
  if (dialog.value === 'SNOOZED') return snoozeProblem(snoozeDate.value)
  return null
})

function open(kind: ProposalDecision): void {
  decision.error.value = null
  note.value = ''
  snoozeDate.value = localDatePlus(7)
  dialog.value = kind
}

async function confirm(name: string): Promise<void> {
  const p = current.value
  const kind = dialog.value
  if (!p || !kind || dialogBlocker.value) return
  let saved: AdvisorProposal | null = null
  const ok = await decision.run(async () => {
    saved = await api.decideProposal(p.id, {
      decision: kind,
      decided_by: name,
      note: note.value.trim() || null,
      snoozed_until: kind === 'SNOOZED' ? snoozeUntil(snoozeDate.value) : null,
      acknowledge_invariants: kind === 'ACCEPTED' && p.touches_invariant && acknowledged.value,
    })
  })
  if (!ok || !saved) return
  dialog.value = null
  const title = p.finding?.title ?? 'The proposal'
  const texts: Record<ProposalDecision, string> = {
    ACCEPTED: `${title}: accepted by ${name}. The implementation brief is below; nothing was changed in Chimera.`,
    SNOOZED: `${title}: snoozed by ${name} until ${formatDate(snoozeDate.value)}.`,
    DONE: `${title}: marked done by ${name}.`,
    REJECTED: `${title}: rejected by ${name}.`,
  }
  notice.value = { tone: kind === 'REJECTED' || kind === 'SNOOZED' ? 'info' : 'success', text: texts[kind] }
  current.value = saved
  await proposals.reload()
}

// --- implementation brief -------------------------------------------------------------
const copied = ref<'ok' | 'failed' | null>(null)
const brief = useAsync(
  async () => (current.value?.has_brief ? api.getProposalBrief(current.value.id) : null),
  { immediate: false },
)
watch(
  () => [current.value?.id, current.value?.has_brief] as const,
  ([id, has]) => {
    copied.value = null
    if (id && has) void brief.reload()
    else brief.data.value = null
  },
  { immediate: true },
)
async function copyBrief(): Promise<void> {
  const text = brief.data.value
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copied.value = 'ok'
  } catch {
    copied.value = 'failed'
  }
}

function invariantLabel(ref: string): string {
  return humanize(ref)
}
</script>

<template>
  <UiNotice tone="info" role="note" class="advisor-never" data-test="never-applies">
    {{ NEVER_APPLIES }}
  </UiNotice>
  <UiNotice v-if="notice" :tone="notice.tone" role="status" dismissible @dismiss="notice = null">
    {{ notice.text }}
  </UiNotice>

  <div class="split">
    <section class="panel glass-panel split-sticky" aria-labelledby="proposal-queue-title">
      <div class="panel-header">
        <h2 id="proposal-queue-title" class="panel-title">
          Proposals <span class="count-label">({{ items.length }})</span>
        </h2>
        <div class="panel-actions d-flex gap-2 align-items-center">
          <label class="visually-hidden" for="proposal-status">Status</label>
          <select id="proposal-status" v-model="statusFilter" class="select input-sm w-auto">
            <option value="">Any status</option>
            <option v-for="s in PROPOSAL_STATUSES" :key="s" :value="s">{{ proposalStatusLabel[s] }}</option>
          </select>
          <button
            type="button"
            class="btn btn-secondary btn-sm btn-icon"
            aria-label="Refresh proposals"
            :disabled="proposals.loading.value"
            @click="proposals.reload()"
          >
            <AppIcon name="refresh" :size="18" />
          </button>
        </div>
      </div>
      <StateBlock
        :source="proposals"
        :empty="items.length === 0"
        empty-icon="advisor"
        :empty-title="statusFilter === 'NEW' ? 'No proposals waiting' : 'No proposals in this state'"
        empty-text="Promote a finding to make it a proposal. Security findings are promoted automatically."
      >
        <template #empty-action>
          <RouterLink to="/advisor/findings" class="btn btn-sm btn-secondary mt-2">Review findings</RouterLink>
        </template>
        <ul class="list" aria-label="Proposal queue">
          <li v-for="p in items" :key="p.id">
            <button
              type="button"
              class="list-item"
              :class="{ active: p.id === current?.id, flagged: p.touches_invariant && (p.status === 'NEW' || p.status === 'SNOOZED') }"
              :aria-current="p.id === current?.id ? 'true' : undefined"
              @click="select(p)"
            >
              <span class="d-flex align-items-center flex-wrap gap-2">
                <span class="pill" :class="proposalStatusBadge[p.status]">{{ proposalStatusLabel[p.status] }}</span>
                <span v-if="p.touches_invariant" class="pill solid tone-danger">Touches invariant</span>
                <span v-if="p.needs_tool_review" class="pill tone-warning">Tool review</span>
                <span class="text-xs text-muted ms-auto text-nowrap">{{ relativeTime(p.created_at) }}</span>
              </span>
              <span class="d-block list-item-title mt-1 advisor-clamp">{{ p.finding?.title ?? 'Finding not found' }}</span>
              <span v-if="p.finding" class="d-flex align-items-center gap-2 mt-2 text-xs">
                <span class="text-secondary">{{ findingKindLabel[p.finding.kind] }}</span>
                <span class="text-muted">&middot;</span>
                <span class="text-muted">Confidence</span>
                <span class="meter" aria-hidden="true">
                  <span class="meter-fill d-block" :class="confidenceBar(p.finding.confidence)" :style="{ width: `${Math.round(p.finding.confidence * 100)}%` }"></span>
                </span>
                <span class="tabular fw-medium">{{ formatPercent(p.finding.confidence) }}</span>
              </span>
            </button>
          </li>
        </ul>
      </StateBlock>
    </section>

    <section v-if="!current" class="panel glass-panel" aria-label="Proposal detail">
      <StateBlock
        :loading="linked.loading.value"
        :error="linked.error.value"
        empty
        empty-icon="advisor"
        empty-title="Nothing selected"
        empty-text="Select a proposal in the queue to read it and decide."
        @retry="linked.reload()"
      />
    </section>
    <section v-else class="panel glass-panel" aria-labelledby="proposal-title" data-test="proposal-detail">
      <div class="panel-header">
        <div class="min-w-0">
          <h2 id="proposal-title" class="panel-title">{{ finding?.title ?? 'Proposal' }}</h2>
          <div class="text-xs text-muted">
            Proposed {{ formatDateTime(current.created_at) }}
            <template v-if="current.origin === 'AUTO_SECURITY'"> &middot; promoted automatically (security)</template>
            <template v-else-if="current.promoted_by"> &middot; promoted by {{ current.promoted_by }}</template>
          </div>
        </div>
        <div class="panel-actions">
          <span class="pill" :class="proposalStatusBadge[current.status]">{{ proposalStatusLabel[current.status] }}</span>
        </div>
      </div>

      <div v-if="current.touches_invariant" class="band tone-danger" data-test="invariant-band">
        <span class="d-flex align-items-center gap-2 flex-wrap">
          <span class="pill solid tone-danger">Touches invariant</span>
          <strong class="band-title">This would change a rule in CLAUDE.md that Chimera must never relax.</strong>
        </span>
        <ul class="advisor-invariants mt-2 mb-0">
          <li v-for="r in current.invariant_refs" :key="r">
            <span class="fw-medium">{{ invariantLabel(r) }}</span> <span class="mono text-xs">{{ r }}</span>
          </li>
          <li v-if="!current.invariant_refs.length">No invariant was named; read the proposed change closely.</li>
        </ul>
        <label v-if="decisions.includes('ACCEPTED')" class="check mt-3 mb-0" data-test="ack-invariants">
          <input v-model="acknowledged" type="checkbox" class="check-input" />
          <span class="check-label">
            I have read which invariants this touches, and I accept that implementing it needs its own review
            and must keep each invariant&rsquo;s test passing.
          </span>
        </label>
      </div>
      <div v-if="current.needs_tool_review" class="band tone-warning">
        <strong class="band-title">New tool or package: review it before adopting.</strong>
        <div class="mt-1">Check the licence, maintainers, last release and open advisories in the provenance below.</div>
      </div>

      <div v-if="current.decided_by || current.snoozed_until || current.decision_note" class="panel-body small">
        <div v-if="current.decided_by">
          {{ humanize(current.status) }} by <strong>{{ current.decided_by }}</strong>, {{ formatDateTime(current.decided_at) }}
        </div>
        <div v-if="current.snoozed_until">Snoozed until {{ formatDateTime(current.snoozed_until) }}; it then returns as new.</div>
        <div v-if="current.decision_note"><span class="text-secondary">Note:</span> {{ current.decision_note }}</div>
      </div>

      <div v-if="canDecide" class="panel-body" data-test="proposal-actions">
        <UiNotice v-if="decision.error.value && !dialog" tone="danger" role="alert">{{ decision.error.value }}</UiNotice>
        <div class="d-flex flex-wrap gap-2">
          <button
            v-if="decisions.includes('ACCEPTED')"
            type="button"
            class="btn btn-primary"
            data-test="accept-proposal"
            :disabled="acceptWhyNot !== null"
            :aria-describedby="acceptWhyNot ? 'accept-why-not' : undefined"
            @click="open('ACCEPTED')"
          >
            Accept&hellip;
          </button>
          <button v-if="decisions.includes('DONE')" type="button" class="btn btn-primary" @click="open('DONE')">
            Mark done&hellip;
          </button>
          <button v-if="decisions.includes('SNOOZED')" type="button" class="btn btn-secondary" @click="open('SNOOZED')">
            Snooze&hellip;
          </button>
          <button v-if="decisions.includes('REJECTED')" type="button" class="btn btn-danger-quiet ms-auto" @click="open('REJECTED')">
            Reject&hellip;
          </button>
        </div>
        <p v-if="acceptWhyNot && decisions.includes('ACCEPTED')" id="accept-why-not" class="field-hint mt-2 mb-0">{{ acceptWhyNot }}</p>
        <p v-else-if="decisions.includes('ACCEPTED')" class="field-hint mt-2 mb-0">
          Accept writes an implementation brief for you or a developer. It changes nothing in Chimera.
        </p>
      </div>

      <div v-if="current.has_brief" class="panel-body" data-test="proposal-brief">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
          <h3 class="section-label mb-0">Implementation brief</h3>
          <span class="text-xs text-secondary">Markdown, shown as plain text</span>
          <button
            type="button"
            class="btn btn-sm btn-secondary ms-auto"
            :disabled="!brief.data.value"
            data-test="copy-brief"
            @click="copyBrief"
          >
            Copy brief
          </button>
        </div>
        <p class="visually-hidden" role="status">{{ copied === 'ok' ? 'Brief copied' : '' }}</p>
        <p v-if="copied === 'ok'" class="field-hint mt-0" aria-hidden="true">Copied to the clipboard.</p>
        <p v-else-if="copied === 'failed'" class="field-error d-block mt-0" role="alert">
          The browser blocked the clipboard. Select the text below and copy it yourself.
        </p>
        <StateBlock :source="brief" :rows="4">
          <pre class="draft-text mono advisor-brief" tabindex="0" aria-label="Implementation brief">{{ brief.data.value }}</pre>
        </StateBlock>
      </div>

      <AdvisorFindingDetail v-if="finding" :finding="finding" :provenance="current.provenance" />
      <div v-else class="panel-body text-secondary">The finding behind this proposal could not be loaded.</div>
    </section>
  </div>

  <NameConfirmDialog
    v-if="dialog && current"
    :title="`${DIALOG[dialog].verb} “${finding?.title ?? 'this proposal'}”?`"
    :confirm-label="DIALOG[dialog].confirm"
    :variant="DIALOG[dialog].variant"
    :busy="decision.busy.value"
    :error="decision.error.value"
    :blocker="dialogBlocker"
    @close="dialog = null"
    @confirm="confirm"
  >
    <template v-if="dialog === 'ACCEPTED'">
      <p>
        Chimera writes an implementation brief from this finding. It does not change any code, setting,
        dependency, prompt or invariant; you implement the brief yourself.
      </p>
      <UiNotice v-if="current.touches_invariant" tone="danger" class="mb-0">
        <span class="notice-title">You acknowledged the invariants this touches</span>
        <span class="mono text-xs">{{ current.invariant_refs.join(', ') || 'none named' }}</span>
      </UiNotice>
    </template>
    <p v-else-if="dialog === 'SNOOZED'">It leaves the queue and returns as new on the date you pick.</p>
    <p v-else-if="dialog === 'DONE'">Record that the brief has been implemented and checked.</p>
    <p v-else>It is closed and will not come back. The finding stays in the findings list.</p>
    <template #fields>
      <div v-if="dialog === 'SNOOZED'" class="mt-3">
        <label class="field-label required" for="snooze-date">Bring it back on</label>
        <input id="snooze-date" v-model="snoozeDate" type="date" class="input" :min="localDatePlus(1)" />
      </div>
      <div class="mt-3">
        <label class="field-label" for="decision-note">Note (optional)</label>
        <textarea id="decision-note" v-model="note" class="input" rows="3" maxlength="4000"></textarea>
        <div class="field-hint">Kept with the decision{{ dialog === 'ACCEPTED' ? ' and copied into the brief' : '' }}.</div>
      </div>
    </template>
  </NameConfirmDialog>
</template>
