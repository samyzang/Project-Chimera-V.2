<script setup lang="ts">
// The Advisor: research topics run by budgeted agents, the findings they bring
// back, proposals for you to decide, and a chat that cites them. Nothing here
// changes Chimera: an accepted proposal is a brief for a human to implement.
// The header strip shows whether the advisor is on and today's budget.
import { computed, onMounted } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { ADVISOR_OFF_STEPS, ADVISOR_OFF_TITLE, budgetView } from '../../lib/advisor'
import { useAdvisorBudget } from '../../lib/advisorStatus'
import AppIcon from '../../components/AppIcon.vue'
import UiNotice from '../../components/UiNotice.vue'

const route = useRoute()
const { budget, offByServer } = useAdvisorBudget()
onMounted(() => void budget.reload())

const tabs = [
  { to: '/advisor', label: 'Proposals', exact: true },
  { to: '/advisor/ask', label: 'Ask', exact: false },
  { to: '/advisor/findings', label: 'Findings', exact: false },
  { to: '/advisor/topics', label: 'Topics & runs', exact: false },
]
function isActive(t: { to: string; exact: boolean }): boolean {
  return t.exact ? route.path === t.to : route.path === t.to || route.path.startsWith(`${t.to}/`)
}

const data = computed(() => budget.data.value)
const view = computed(() => (data.value ? budgetView(data.value) : null))
const off = computed(() => offByServer.value || data.value?.enabled === false)
</script>

<template>
  <header class="page-head mb-3">
    <div class="page-head-text">
      <h1 class="page-title">Advisor</h1>
      <p class="page-lede">
        Research on the tools, facts and dependencies Chimera relies on, brought back as findings for
        you to judge. The advisor only reads and reports.
      </p>
    </div>
  </header>

  <section class="panel glass-panel advisor-strip" aria-labelledby="advisor-budget-title" data-test="advisor-budget">
    <h2 id="advisor-budget-title" class="visually-hidden">Advisor status and today&rsquo;s budget</h2>
    <div v-if="budget.error.value" class="panel-body">
      <UiNotice tone="warning" class="mb-0" role="alert">
        Could not load today&rsquo;s budget: {{ budget.error.value }}
        <template #action>
          <button type="button" class="btn btn-sm btn-secondary" @click="budget.reload()">Try again</button>
        </template>
      </UiNotice>
    </div>
    <div v-else-if="!data" class="skeleton" aria-busy="true">
      <span class="visually-hidden">Loading today&rsquo;s budget</span>
      <span v-for="n in 2" :key="n" class="skeleton-line" aria-hidden="true"></span>
    </div>
    <div v-else class="panel-body d-flex align-items-start gap-3">
      <div class="figures advisor-figures flex-fill">
      <div>
        <div class="figure-label">Advisor</div>
        <div class="figure-value">
          <span v-if="off" class="pill solid tone-neutral pill-lg">Off</span>
          <span v-else class="pill solid tone-success pill-lg">On</span>
        </div>
        <div class="text-xs text-secondary mt-1">Budget day {{ data.day }} (UTC)</div>
      </div>
      <div>
        <div class="figure-label">Research runs today</div>
        <div class="figure-value" data-test="budget-runs">{{ view?.runsText }}</div>
        <div class="text-xs text-secondary mt-1">{{ view?.runsLeftText }}</div>
      </div>
      <div>
        <div class="figure-label">Estimated spend today</div>
        <div class="figure-value" data-test="budget-spend">{{ view?.spendText }}</div>
        <div class="d-flex align-items-center gap-2 mt-1">
          <span class="meter" aria-hidden="true">
            <span class="meter-fill d-block" :class="view?.spendTone" :style="{ width: `${Math.round((view?.spendRatio ?? 0) * 100)}%` }"></span>
          </span>
          <span class="text-xs text-secondary">{{ view?.spendLeftText }}</span>
        </div>
      </div>
      <div>
        <div class="figure-label">In progress</div>
        <div class="figure-value advisor-activity">{{ view?.activityText }}</div>
        <div class="text-xs text-secondary mt-1">
          Per run: at most {{ data.max_tool_calls_per_run }} tool calls, {{ data.max_tokens_per_run.toLocaleString('en-US') }} tokens
        </div>
      </div>
      </div>
      <button
        type="button"
        class="btn btn-secondary btn-sm btn-icon advisor-strip-refresh flex-shrink-0"
        aria-label="Refresh the budget"
        :disabled="budget.loading.value"
        @click="budget.reload()"
      >
        <AppIcon name="refresh" :size="18" />
      </button>
    </div>
  </section>

  <UiNotice v-if="off" tone="warning" role="status" data-test="advisor-off">
    <span class="notice-title">{{ ADVISOR_OFF_TITLE }}</span>
    No research runs and no questions are answered until it is on. {{ ADVISOR_OFF_STEPS }}
    Existing findings and proposals stay readable, and you can still decide on proposals.
  </UiNotice>
  <UiNotice v-else-if="view?.capReached" tone="warning" role="status">
    <span class="notice-title">Today&rsquo;s research budget is used up</span>
    No new run can start until midnight UTC. Questions are still answered from what is already known.
  </UiNotice>

  <nav aria-label="Advisor sections">
    <ul class="tabs glass-panel">
      <li v-for="t in tabs" :key="t.to">
        <RouterLink
          :to="t.to"
          class="tab"
          :class="{ active: isActive(t) }"
          :aria-current="isActive(t) ? 'page' : undefined"
          active-class=""
          exact-active-class=""
        >{{ t.label }}</RouterLink>
      </li>
    </ul>
  </nav>
  <RouterView />
</template>
