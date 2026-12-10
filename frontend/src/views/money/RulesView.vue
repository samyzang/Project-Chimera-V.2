<script setup lang="ts">
// Standing transfer rules between one entity's own accounts, approved once.
import { computed, reactive, ref } from 'vue'
import { api } from '../../api'
import type { RuleIn, TransferRule } from '../../api/types'
import { TRANSFER_RULE_KINDS } from '../../api/types'
import ModalDialog from '../../components/ModalDialog.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { formatDateTime, humanize, ruleStatusBadge } from '../../lib/format'
import { formatMoney, moneyInputProblem, normalizeMoneyInput } from '../../lib/money'
import { useAccounts, useEntities } from '../../lib/register'
import { describeRule, percentProblem } from '../../lib/treasury'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const { entities, entityName, existing } = useEntities()
const { accounts, label: accountLabel, ofEntity, byId: accountsById } = useAccounts()
const rules = useAsync(() => api.listRules())
const rows = computed(() => rules.data.value ?? [])
const notice = ref<string | null>(null)

// --- propose ------------------------------------------------------------------
const proposing = ref(false)
const form = reactive({
  entity_id: '',
  from_account_id: '',
  to_account_id: '',
  kind: 'PERCENT_OF_DEPOSIT' as RuleIn['kind'],
  parameter: '',
  per_transfer_cap: '',
  monthly_cap: '',
  description: '',
})
const entityAccounts = computed(() => (form.entity_id ? ofEntity(form.entity_id) : []))
const problems = computed(() => {
  const p: string[] = []
  if (!form.entity_id) p.push('Choose the entity.')
  if (!form.from_account_id || !form.to_account_id) p.push('Choose both accounts.')
  else if (form.from_account_id === form.to_account_id) p.push('The two accounts must differ.')
  const param = form.kind === 'PERCENT_OF_DEPOSIT'
    ? percentProblem(form.parameter)
    : moneyInputProblem(form.parameter, { allowZero: true })
  if (param) p.push(`${form.kind === 'PERCENT_OF_DEPOSIT' ? 'Percent' : 'Balance to keep'}: ${param}`)
  const per = moneyInputProblem(form.per_transfer_cap)
  if (per) p.push(`Per-transfer cap: ${per}`)
  const month = moneyInputProblem(form.monthly_cap)
  if (month) p.push(`Monthly cap: ${month}`)
  return p
})
const propose = useAction()
function openPropose(): void {
  propose.error.value = null
  Object.assign(form, {
    entity_id: '', from_account_id: '', to_account_id: '', kind: 'PERCENT_OF_DEPOSIT',
    parameter: '', per_transfer_cap: '', monthly_cap: '', description: '',
  })
  proposing.value = true
}
function onEntityChange(): void {
  form.from_account_id = ''
  form.to_account_id = ''
}
async function submitPropose(): Promise<void> {
  if (problems.value.length) return
  const parameters: Record<string, string> = form.kind === 'PERCENT_OF_DEPOSIT'
    ? { percent: form.parameter.trim().replace(/%$/, '') }
    : { keep_balance: normalizeMoneyInput(form.parameter) }
  const ok = await propose.run(() =>
    api.proposeRule({
      entity_id: form.entity_id,
      from_account_id: form.from_account_id,
      to_account_id: form.to_account_id,
      kind: form.kind,
      parameters,
      per_transfer_cap: normalizeMoneyInput(form.per_transfer_cap),
      monthly_cap: normalizeMoneyInput(form.monthly_cap),
      description: form.description.trim() || null,
    }),
  )
  if (ok) {
    proposing.value = false
    notice.value = 'Rule proposed. It does nothing until you approve it.'
    await rules.reload()
  }
}

// --- approve / pause ----------------------------------------------------------
const approving = ref<TransferRule | null>(null)
const decide = useAction()
function openApprove(r: TransferRule): void {
  decide.error.value = null
  approving.value = r
}
async function confirmApprove(name: string): Promise<void> {
  const r = approving.value
  if (!r) return
  const ok = await decide.run(() => api.approveRule(r.id, name))
  if (ok) {
    approving.value = null
    notice.value = `Rule approved by ${name}. It runs on settled deposits from now on, within both caps.`
    await rules.reload()
  }
}
const pause = useAction()
async function pauseRule(r: TransferRule): Promise<void> {
  const ok = await pause.run(() => api.pauseRule(r.id))
  if (ok) {
    notice.value = 'Rule paused. It moves nothing until you approve it again.'
    await rules.reload()
  }
}
const unverified = (r: TransferRule): boolean =>
  [r.from_account_id, r.to_account_id].some((id) => !accountsById.value.get(id)?.verified_at)
</script>

<template>
  <div class="panel glass-panel mb-3">
    <div class="panel-body small">
      <div class="fw-semibold mb-1">How a standing rule works</div>
      <ul class="mb-0 ps-3">
        <li>It runs on its own only between two accounts of the <strong>same entity</strong>, after a deposit settles, and only within <strong>both caps</strong>: per transfer and per month.</li>
        <li>An amount over either cap is never split to fit. It becomes <strong>one request for the full amount</strong> that waits for your approval on the Transfers tab.</li>
        <li>Money to another entity, to you or to anyone else is never automatic; each one needs your approval.</li>
      </ul>
    </div>
  </div>

  <div v-if="notice" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      {{ notice }}
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>
  <div v-if="pause.error.value" class="notice tone-danger" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ pause.error.value }}</div></div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h3 class="panel-title">Transfer rules</h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm btn-primary" :disabled="!existing.length" @click="openPropose">Propose a rule</button>
      </div>
    </div>
    <StateBlock
      :loading="(rules.loading.value || entities.loading.value || accounts.loading.value) && !rules.data.value"
      :error="rules.error.value ?? entities.error.value ?? accounts.error.value"
      :empty="rows.length === 0"
      empty-title="No standing rules"
      empty-text="For example: move 30% of each settled deposit from operating to the tax reserve."
      @retry="rules.reload(); entities.reload(); accounts.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table" data-test="rules-table">
          <thead>
            <tr><th>Entity</th><th>From &rarr; to</th><th>Moves</th><th class="text-end">Per transfer</th><th class="text-end">Per month</th><th>Status</th><th class="w-1"></th></tr>
          </thead>
          <tbody>
            <tr v-for="r in rows" :key="r.id">
              <td class="fw-semibold small">{{ entityName(r.entity_id) }}</td>
              <td class="small text-nowrap">{{ accountLabel(r.from_account_id) }} &rarr; {{ accountLabel(r.to_account_id) }}</td>
              <td class="small">
                {{ describeRule(r) }}
                <div v-if="r.description" class="text-secondary">{{ r.description }}</div>
              </td>
              <td class="text-end text-nowrap">{{ formatMoney(r.per_transfer_cap) }}</td>
              <td class="text-end text-nowrap">{{ formatMoney(r.monthly_cap) }}</td>
              <td class="small">
                <span class="pill" :class="ruleStatusBadge[r.status]">{{ humanize(r.status) }}</span>
                <div v-if="r.approved_by" class="text-secondary">{{ r.approved_by }}, {{ formatDateTime(r.approved_at) }}</div>
              </td>
              <td class="text-nowrap">
                <button v-if="r.status !== 'ACTIVE'" type="button" class="btn btn-sm btn-primary" @click="openApprove(r)">Approve&hellip;</button>
                <button v-else type="button" class="btn btn-sm" :disabled="pause.busy.value" @click="pauseRule(r)">Pause</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <ModalDialog v-if="proposing" title="Propose a standing rule" size="lg" @close="proposing = false">
    <form id="rule-form" @submit.prevent="submitPropose">
      <div class="row g-3">
        <div class="col-md-4">
          <label class="field-label required" for="ru-e">Entity</label>
          <select id="ru-e" v-model="form.entity_id" class="select" @change="onEntityChange">
            <option value="" disabled>Choose</option>
            <option v-for="e in existing" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="field-label required" for="ru-f">From</label>
          <select id="ru-f" v-model="form.from_account_id" class="select" :disabled="!form.entity_id">
            <option value="" disabled>Choose</option>
            <option v-for="a in entityAccounts" :key="a.id" :value="a.id">{{ accountLabel(a.id) }}</option>
          </select>
        </div>
        <div class="col-md-4">
          <label class="field-label required" for="ru-t">To</label>
          <select id="ru-t" v-model="form.to_account_id" class="select" :disabled="!form.entity_id">
            <option value="" disabled>Choose</option>
            <option v-for="a in entityAccounts" :key="a.id" :value="a.id" :disabled="a.id === form.from_account_id">{{ accountLabel(a.id) }}</option>
          </select>
        </div>
        <div v-if="form.entity_id && entityAccounts.length < 2" class="col-12 small text-notice">
          This entity needs two registered accounts. A rule never moves money to another entity.
        </div>
        <div class="col-md-6">
          <label class="field-label" for="ru-k">Kind</label>
          <select id="ru-k" v-model="form.kind" class="select">
            <option v-for="k in TRANSFER_RULE_KINDS" :key="k" :value="k">
              {{ k === 'PERCENT_OF_DEPOSIT' ? 'A percent of each settled deposit' : 'Sweep everything above a balance' }}
            </option>
          </select>
        </div>
        <div class="col-md-6">
          <label class="field-label required" for="ru-p">{{ form.kind === 'PERCENT_OF_DEPOSIT' ? 'Percent' : 'Balance to keep (USD)' }}</label>
          <input id="ru-p" v-model="form.parameter" class="input" inputmode="decimal" :placeholder="form.kind === 'PERCENT_OF_DEPOSIT' ? '30' : '10000'" />
        </div>
        <div class="col-md-6">
          <label class="field-label required" for="ru-c1">Per-transfer cap</label>
          <input id="ru-c1" v-model="form.per_transfer_cap" class="input" inputmode="decimal" placeholder="5000" />
        </div>
        <div class="col-md-6">
          <label class="field-label required" for="ru-c2">Monthly cap</label>
          <input id="ru-c2" v-model="form.monthly_cap" class="input" inputmode="decimal" placeholder="20000" />
        </div>
        <div class="col-12">
          <label class="field-label" for="ru-d">Description</label>
          <input id="ru-d" v-model="form.description" class="input" maxlength="2000" placeholder="Why this rule exists, for the record" />
        </div>
      </div>
      <div v-if="propose.error.value" class="notice tone-danger mt-3 mb-0" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ propose.error.value }}</div></div>
    </form>
    <template #footer>
      <span v-if="problems.length && form.entity_id" class="small text-secondary me-auto">{{ problems[0] }}</span>
      <button type="button" class="btn" @click="proposing = false">Cancel</button>
      <button type="submit" form="rule-form" class="btn btn-primary" :disabled="problems.length > 0 || propose.busy.value">Propose rule</button>
    </template>
  </ModalDialog>

  <NameConfirmDialog
    v-if="approving"
    title="Approve this standing rule"
    confirm-label="Approve rule"
    variant="success"
    :busy="decide.busy.value"
    :error="decide.error.value"
    :blocker="unverified(approving) ? 'Verify both accounts on the Accounts tab first.' : null"
    @close="approving = null"
    @confirm="confirmApprove"
  >
    <dl class="dl small mb-2">
      <dt>Entity</dt><dd>{{ entityName(approving.entity_id) }}</dd>
      <dt>From &rarr; to</dt><dd>{{ accountLabel(approving.from_account_id) }} &rarr; {{ accountLabel(approving.to_account_id) }}</dd>
      <dt>Moves</dt><dd>{{ describeRule(approving) }}</dd>
      <dt>Per transfer</dt><dd>at most {{ formatMoney(approving.per_transfer_cap) }}</dd>
      <dt>Per month</dt><dd>at most {{ formatMoney(approving.monthly_cap) }}</dd>
    </dl>
    <p class="small text-secondary mb-0">
      Once approved, it runs without asking, but only within both caps. Anything larger becomes one request
      for the full amount that waits for you; it is never split.
    </p>
  </NameConfirmDialog>
</template>
