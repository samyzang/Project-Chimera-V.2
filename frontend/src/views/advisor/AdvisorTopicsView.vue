<script setup lang="ts">
// Page pattern: list (two data tables: standing research topics, then recent
// runs). A run reads public sources within today's caps and reports findings;
// it never changes Chimera.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api } from '../../api'
import type { AdvisorTopic, TopicKind } from '../../api/types'
import { TOPIC_KINDS } from '../../api/types'
import AppIcon from '../../components/AppIcon.vue'
import ModalDialog from '../../components/ModalDialog.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import UiNotice from '../../components/UiNotice.vue'
import {
  budgetView,
  cadenceLabel,
  formatTokens,
  formatUsdEstimate,
  runStatusBadge,
  stopReasonLabel,
} from '../../lib/advisor'
import { refreshAdvisorBudget, useAdvisorAction, useAdvisorBudget } from '../../lib/advisorStatus'
import { formatDateTime, humanize, relativeTime } from '../../lib/format'
import { operatorName } from '../../lib/operator'
import { useAsync } from '../../lib/useAsync'

const { budget, offByServer } = useAdvisorBudget()
const off = computed(() => offByServer.value || budget.data.value?.enabled === false)
const capReached = computed(() => (budget.data.value ? budgetView(budget.data.value).capReached : false))

const topics = useAsync(() => api.listAdvisorTopics())
const runs = useAsync(() => api.listAdvisorRuns({ limit: 30 }))
const topicTitle = (id: string): string => topics.data.value?.find((t) => t.id === id)?.title ?? 'Deleted topic'

// While a run is queued or running, refresh every 15 seconds.
const active = computed(() => (runs.data.value ?? []).some((r) => r.status === 'QUEUED' || r.status === 'RUNNING'))
let timer: number | undefined
watch(
  active,
  (on) => {
    window.clearInterval(timer)
    timer = on
      ? window.setInterval(() => {
          void runs.reload()
          refreshAdvisorBudget()
        }, 15000)
      : undefined
  },
  { immediate: true },
)
onBeforeUnmount(() => window.clearInterval(timer))

const notice = ref<{ tone: 'success' | 'danger'; text: string } | null>(null)

// --- enabled toggle -------------------------------------------------------------
const toggling = ref<string | null>(null)
async function toggle(t: AdvisorTopic, enabled: boolean): Promise<void> {
  toggling.value = t.id
  try {
    await api.updateAdvisorTopic(t.id, { enabled })
    await topics.reload()
  } catch (err) {
    notice.value = { tone: 'danger', text: `Could not ${enabled ? 'turn on' : 'pause'} “${t.title}”: ${err instanceof Error ? err.message : String(err)}` }
    await topics.reload()
  } finally {
    toggling.value = null
  }
}

// --- run now --------------------------------------------------------------------
const running = ref<AdvisorTopic | null>(null)
const run = useAdvisorAction()
function openRun(t: AdvisorTopic): void {
  run.error.value = null
  running.value = t
}
async function confirmRun(name: string): Promise<void> {
  const t = running.value
  if (!t) return
  const ok = await run.run(() => api.startAdvisorRun(t.id, name))
  if (!ok) return
  running.value = null
  notice.value = { tone: 'success', text: `Research on “${t.title}” is queued. It shows below and its findings appear under Findings.` }
  await runs.reload()
  refreshAdvisorBudget()
}

// --- add topic --------------------------------------------------------------------
const adding = ref(false)
const draft = ref({ title: '', description: '', kind: 'CUSTOM' as TopicKind, cadence: '' })
const triedSave = ref(false)
const add = useAdvisorAction()
const titleProblem = computed(() => {
  const n = draft.value.title.trim().length
  return n < 3 ? 'Give the topic a title of at least 3 characters.' : n > 200 ? 'Keep the title under 200 characters.' : null
})
const descriptionProblem = computed(() =>
  draft.value.description.trim().length < 10 ? 'Describe what to watch in at least 10 characters.' : null,
)
function openAdd(): void {
  draft.value = { title: '', description: '', kind: 'CUSTOM', cadence: '' }
  triedSave.value = false
  add.error.value = null
  adding.value = true
}
async function saveTopic(): Promise<void> {
  triedSave.value = true
  if (titleProblem.value || descriptionProblem.value) return
  const d = draft.value
  const ok = await add.run(() =>
    api.createAdvisorTopic({
      title: d.title.trim(),
      description: d.description.trim(),
      kind: d.kind,
      cadence_hours: d.cadence ? Number(d.cadence) : null,
      created_by: operatorName.value || 'user',
    }),
  )
  if (!ok) return
  adding.value = false
  notice.value = { tone: 'success', text: `Topic “${d.title.trim()}” added.` }
  await topics.reload()
}

// --- delete topic -------------------------------------------------------------------
const deleting = ref<AdvisorTopic | null>(null)
const del = useAdvisorAction()
async function confirmDelete(): Promise<void> {
  const t = deleting.value
  if (!t) return
  const ok = await del.run(() => api.deleteAdvisorTopic(t.id))
  if (!ok) return
  deleting.value = null
  notice.value = { tone: 'success', text: `Topic “${t.title}” deleted. Its findings stay in the findings list.` }
  await Promise.all([topics.reload(), runs.reload()])
}
</script>

<template>
  <UiNotice v-if="notice" :tone="notice.tone" :role="notice.tone === 'danger' ? 'alert' : 'status'" dismissible @dismiss="notice = null">
    {{ notice.text }}
  </UiNotice>

  <section class="panel glass-panel mb-4" aria-labelledby="topics-title">
    <div class="panel-header">
      <div class="min-w-0">
        <h2 id="topics-title" class="panel-title">Research topics <span class="count-label">({{ topics.data.value?.length ?? 0 }})</span></h2>
        <div class="text-xs text-muted">Topics become public web and GitHub queries, so they hold only public material.</div>
      </div>
      <div class="panel-actions d-flex gap-2">
        <button type="button" class="btn btn-sm btn-secondary btn-icon" aria-label="Refresh topics" :disabled="topics.loading.value" @click="topics.reload()">
          <AppIcon name="refresh" :size="18" />
        </button>
        <button type="button" class="btn btn-sm btn-primary" @click="openAdd">Add a topic</button>
      </div>
    </div>
    <StateBlock
      :source="topics"
      :empty="(topics.data.value ?? []).length === 0"
      empty-icon="advisor"
      empty-title="No research topics"
      empty-text="Add a topic for the advisor to watch."
    >
      <div class="panel-sheet table-scroll" tabindex="0" role="region" aria-label="Topics table">
        <table class="data-table" data-test="topics-table">
          <thead>
            <tr>
              <th>Topic</th>
              <th>Cadence</th>
              <th>Scheduled</th>
              <th>Last run</th>
              <th>Next due</th>
              <th class="w-1"><span class="visually-hidden">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="t in topics.data.value ?? []" :key="t.id">
              <td class="cell-main">
                <div class="fw-semibold">{{ t.title }}</div>
                <div class="text-xs text-muted">{{ humanize(t.kind) }} &middot; <span class="mono">{{ t.slug }}</span></div>
                <div class="text-secondary small advisor-clamp">{{ t.description }}</div>
              </td>
              <td class="small text-nowrap">{{ cadenceLabel(t.cadence_hours) }}</td>
              <td>
                <label class="check switch mb-0 small">
                  <input
                    type="checkbox"
                    class="check-input"
                    :checked="t.enabled"
                    :disabled="toggling === t.id"
                    :aria-label="`Run “${t.title}” on its schedule`"
                    @change="toggle(t, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="check-label" aria-hidden="true">{{ t.enabled ? 'On' : 'Paused' }}</span>
                </label>
              </td>
              <td class="small text-nowrap">{{ t.last_run_at ? relativeTime(t.last_run_at) : 'Never' }}</td>
              <td class="small text-nowrap">
                <template v-if="!t.enabled || t.cadence_hours === null"><span class="text-secondary">Not scheduled</span></template>
                <template v-else-if="t.next_due_at">{{ formatDateTime(t.next_due_at) }}</template>
                <template v-else>At the next scheduler pass</template>
              </td>
              <td class="w-1">
                <div class="btn-group justify-content-end flex-nowrap">
                  <button
                    type="button"
                    class="btn btn-sm btn-secondary"
                    data-test="run-now"
                    :disabled="off"
                    :aria-describedby="off ? 'run-off-hint' : undefined"
                    @click="openRun(t)"
                  >Run now&hellip;</button>
                  <button type="button" class="btn btn-sm btn-danger-quiet" @click="del.error.value = null; deleting = t">Delete&hellip;</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="off" id="run-off-hint" class="panel-footer text-secondary small mb-0">
        Run now is unavailable while the advisor is off.
      </p>
    </StateBlock>
  </section>

  <section class="panel glass-panel" aria-labelledby="runs-title">
    <div class="panel-header">
      <div class="min-w-0">
        <h2 id="runs-title" class="panel-title">Recent runs</h2>
        <div class="text-xs text-muted">Cost is an estimate from reported token use at the configured prices.</div>
      </div>
      <div class="panel-actions d-flex gap-2 align-items-center">
        <span v-if="active" class="text-xs text-secondary">Updates every 15 s while a run is active</span>
        <button type="button" class="btn btn-sm btn-secondary btn-icon" aria-label="Refresh runs" :disabled="runs.loading.value" @click="runs.reload()">
          <AppIcon name="refresh" :size="18" />
        </button>
      </div>
    </div>
    <StateBlock
      :source="runs"
      :empty="(runs.data.value ?? []).length === 0"
      empty-icon="advisor"
      empty-title="No runs yet"
      empty-text="Scheduled topics run on their cadence; Run now starts one straight away."
    >
      <div class="panel-sheet table-scroll" tabindex="0" role="region" aria-label="Runs table">
        <table class="data-table" data-test="runs-table">
          <thead>
            <tr>
              <th>Started</th>
              <th>Topic</th>
              <th>Status</th>
              <th>Stopped by</th>
              <th class="text-end">Tool calls</th>
              <th class="text-end">Tokens in / out</th>
              <th class="text-end">Est. cost</th>
              <th class="text-end">Findings</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in runs.data.value ?? []" :key="r.id" :class="{ 'row-danger': r.status === 'FAILED' }">
              <td class="small text-nowrap">
                <div>{{ relativeTime(r.started_at ?? r.created_at) }}</div>
                <div class="text-xs text-muted">{{ humanize(r.trigger) }}<template v-if="r.requested_by"> &middot; {{ r.requested_by }}</template></div>
              </td>
              <td class="small">{{ topicTitle(r.topic_id) }}</td>
              <td><span class="pill" :class="runStatusBadge[r.status]">{{ humanize(r.status) }}</span></td>
              <td class="small">
                <div>{{ stopReasonLabel(r.stop_reason) }}</div>
                <div v-if="r.stop_detail" class="text-xs text-secondary advisor-clamp">{{ r.stop_detail }}</div>
              </td>
              <td class="text-end small">
                <div class="tabular">{{ r.tool_calls }}</div>
                <div class="text-xs text-muted text-nowrap">{{ r.web_search_requests }} search &middot; {{ r.web_fetch_requests }} fetch &middot; {{ r.github_requests }} GitHub</div>
              </td>
              <td class="text-end small tabular text-nowrap">{{ formatTokens(r.input_tokens) }} / {{ formatTokens(r.output_tokens) }}</td>
              <td class="text-end small tabular text-nowrap">{{ formatUsdEstimate(r.estimated_cost_usd) }}</td>
              <td class="text-end small text-nowrap">
                <RouterLink v-if="r.findings_new" :to="{ path: '/advisor/findings' }">{{ r.findings_new }} new</RouterLink>
                <span v-else class="text-secondary">0 new</span>
                <div class="text-xs text-muted">{{ r.findings_seen_again }} again &middot; {{ r.findings_rejected }} rejected</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </section>

  <NameConfirmDialog
    v-if="running"
    :title="`Run research on “${running.title}” now?`"
    confirm-label="Start research run"
    :busy="run.busy.value"
    :error="run.error.value"
    name-hint="Recorded as the person who asked for this run."
    @close="running = null"
    @confirm="confirmRun"
  >
    <p>
      A research agent reads public web pages and GitHub for this topic and reports findings. It changes nothing
      in Chimera.
    </p>
    <dl v-if="budget.data.value" class="dl small mb-0">
      <dt>Runs left today</dt>
      <dd class="tabular">{{ budget.data.value.runs_remaining }} of {{ budget.data.value.max_runs_per_day }}</dd>
      <dt>Spend left today</dt>
      <dd class="tabular">{{ budgetView(budget.data.value).spendLeftText }}</dd>
      <dt>Per-run caps</dt>
      <dd>{{ budget.data.value.max_tool_calls_per_run }} tool calls, {{ budget.data.value.max_tokens_per_run.toLocaleString('en-US') }} tokens</dd>
    </dl>
    <p v-if="capReached" class="text-danger fw-medium mt-2 mb-0">Today&rsquo;s budget looks used up; the server will refuse a new run.</p>
  </NameConfirmDialog>

  <ModalDialog v-if="adding" title="Add a research topic" @close="adding = false">
    <form id="add-topic-form" novalidate @submit.prevent="saveTopic">
      <div class="mb-3">
        <label class="field-label required" for="topic-title">Title</label>
        <input id="topic-title" v-model="draft.title" class="input" maxlength="200" :class="{ 'is-invalid': triedSave && titleProblem }" :aria-invalid="triedSave && !!titleProblem" aria-describedby="topic-title-error" />
        <div id="topic-title-error" class="field-error">{{ titleProblem }}</div>
      </div>
      <div class="mb-3">
        <label class="field-label required" for="topic-description">What to watch</label>
        <textarea id="topic-description" v-model="draft.description" class="input" rows="4" maxlength="4000" :class="{ 'is-invalid': triedSave && descriptionProblem }" :aria-invalid="triedSave && !!descriptionProblem" aria-describedby="topic-description-hint topic-description-error"></textarea>
        <div id="topic-description-hint" class="field-hint">Public terms only: package names, standards, agencies. Never client names or workload details.</div>
        <div id="topic-description-error" class="field-error">{{ descriptionProblem }}</div>
      </div>
      <div class="row g-2">
        <div class="col-md-6">
          <label class="field-label" for="topic-kind">Kind</label>
          <select id="topic-kind" v-model="draft.kind" class="select">
            <option v-for="k in TOPIC_KINDS" :key="k" :value="k">{{ humanize(k) }}</option>
          </select>
        </div>
        <div class="col-md-6">
          <label class="field-label" for="topic-cadence">Cadence</label>
          <select id="topic-cadence" v-model="draft.cadence" class="select">
            <option value="">Only when I run it</option>
            <option value="24">Daily</option>
            <option value="72">Every 3 days</option>
            <option value="168">Weekly</option>
            <option value="720">Every 30 days</option>
          </select>
        </div>
      </div>
      <UiNotice v-if="add.error.value" tone="danger" class="mt-3 mb-0" role="alert">{{ add.error.value }}</UiNotice>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="adding = false">Cancel</button>
      <button type="submit" form="add-topic-form" class="btn btn-primary" :disabled="add.busy.value">
        <span v-if="add.busy.value" class="spinner" aria-hidden="true"></span>
        Add topic
      </button>
    </template>
  </ModalDialog>

  <ModalDialog v-if="deleting" :title="`Delete the topic “${deleting.title}”?`" size="sm" @close="deleting = null">
    <p class="mb-0">
      Its schedule and run history are deleted. Findings it produced stay in the findings list, and proposals are kept.
    </p>
    <UiNotice v-if="del.error.value" tone="danger" class="mt-3 mb-0" role="alert">{{ del.error.value }}</UiNotice>
    <template #footer>
      <button type="button" class="btn btn-secondary" data-autofocus @click="deleting = null">Cancel</button>
      <button type="button" class="btn btn-danger" :disabled="del.busy.value" @click="confirmDelete">Delete topic</button>
    </template>
  </ModalDialog>
</template>
