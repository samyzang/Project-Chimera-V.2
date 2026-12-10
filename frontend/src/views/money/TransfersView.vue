<script setup lang="ts">
// Every movement of money, who asked for it, who approved it and when.
// A proposed transfer moves only after a named human approves it.
import { computed, ref, watch } from 'vue'
import { api } from '../../api'
import type { ApproveTransferOut, Transfer, TransferStatus } from '../../api/types'
import { TRANSFER_STATUSES } from '../../api/types'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import TransferRequestDialog from '../../components/TransferRequestDialog.vue'
import { formatDateTime, humanize, relativeTime, transferStatusBadge } from '../../lib/format'
import { compareMoney, formatMoney } from '../../lib/money'
import { useAccounts, useEntities } from '../../lib/register'
import { describeRule } from '../../lib/treasury'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const statusFilter = ref<TransferStatus | ''>('')
const { entities, entityName, existing } = useEntities()
const { accounts, byId: accountsById, label: accountLabel } = useAccounts()
const payees = useAsync(() => api.listPayees())
const rules = useAsync(() => api.listRules())
const transfers = useAsync(() => api.listTransfers({ status: statusFilter.value || undefined }))
watch(statusFilter, () => void transfers.reload())

const rows = computed(() =>
  [...(transfers.data.value ?? [])].sort(
    (a, b) => Number(b.status === 'PROPOSED') - Number(a.status === 'PROPOSED') || b.created_at.localeCompare(a.created_at),
  ),
)
const proposedCount = computed(() => rows.value.filter((t) => t.status === 'PROPOSED').length)
const payeeById = computed(() => new Map((payees.data.value ?? []).map((p) => [p.id, p] as const)))
const ruleById = computed(() => new Map((rules.data.value ?? []).map((r) => [r.id, r] as const)))

function destination(t: Transfer): string {
  if (t.to_account_id) {
    const acc = accountsById.value.get(t.to_account_id)
    const owner = acc && acc.entity_id !== t.entity_id ? `${entityName(acc.entity_id)} · ` : ''
    return `${owner}${accountLabel(t.to_account_id)}`
  }
  const payee = t.payee_id ? payeeById.value.get(t.payee_id) : undefined
  return payee ? `Payee: ${payee.name}` : 'Unknown payee'
}

function ruleText(t: Transfer): string | null {
  const rule = t.rule_id ? ruleById.value.get(t.rule_id) : undefined
  return rule ? describeRule(rule) : null
}

/** For a rule transfer held for approval: which cap the full amount is over. */
function overCap(t: Transfer): string | null {
  if (t.origin !== 'RULE' || t.within_rule_limits || !t.rule_id) return null
  const rule = ruleById.value.get(t.rule_id)
  if (!rule) return null
  if (compareMoney(t.amount, rule.per_transfer_cap) > 0) {
    return `Over the rule's per-transfer cap of ${formatMoney(rule.per_transfer_cap)}`
  }
  if (compareMoney(t.amount, rule.monthly_cap) > 0) {
    return `Over the rule's monthly cap of ${formatMoney(rule.monthly_cap)}`
  }
  return null
}

// --- decisions --------------------------------------------------------------
const dialog = ref<{ kind: 'approve' | 'reject'; transfer: Transfer } | null>(null)
const decide = useAction()
const notice = ref<{ tone: 'success' | 'warning'; text: string } | null>(null)
function open(kind: 'approve' | 'reject', transfer: Transfer): void {
  decide.error.value = null
  dialog.value = { kind, transfer }
}
async function confirm(name: string): Promise<void> {
  const d = dialog.value
  if (!d) return
  let approved: ApproveTransferOut | null = null
  const ok = await decide.run(async () => {
    if (d.kind === 'approve') approved = await api.approveTransfer(d.transfer.id, name)
    else await api.rejectTransfer(d.transfer.id, name)
  })
  if (!ok) return
  dialog.value = null
  const amount = formatMoney(d.transfer.amount)
  if (d.kind === 'reject') {
    notice.value = { tone: 'success', text: `${amount} rejected by ${name}. Nothing was sent.` }
  } else if ((approved as ApproveTransferOut | null)?.execution_queued) {
    notice.value = { tone: 'success', text: `${amount} approved by ${name}. A worker sends it once.` }
  } else {
    notice.value = { tone: 'warning', text: `${amount} approved, but sending could not be queued. Check that the worker and Redis are running.` }
  }
  await transfers.reload()
}

const requesting = ref<'transfer' | 'draw' | null>(null)
async function onRequested(t: Transfer): Promise<void> {
  requesting.value = null
  notice.value = { tone: 'success', text: `${formatMoney(t.amount)} requested. It waits below for approval.` }
  await transfers.reload()
}
</script>

<template>
  <div v-if="notice" class="notice" :class="`tone-${notice.tone}`" role="status">
    <AppIcon :name="notice.tone === 'success' ? 'check' : 'alert'" class="notice-icon" />
    <div class="notice-content">
      {{ notice.text }}
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h2 class="panel-title">
        Transfers
        <span v-if="proposedCount" class="pill tone-warning ms-2">{{ proposedCount }} waiting for approval</span>
      </h2>
      <div class="panel-actions d-flex flex-wrap gap-2">
        <label class="visually-hidden" for="transfer-status">Status</label>
        <select id="transfer-status" v-model="statusFilter" class="select input-sm w-auto">
          <option value="">Any status</option>
          <option v-for="s in TRANSFER_STATUSES" :key="s" :value="s">{{ humanize(s) }}</option>
        </select>
        <button type="button" class="btn btn-sm btn-secondary btn-icon" aria-label="Refresh transfers" data-tip="Refresh transfers" :disabled="transfers.loading.value" @click="transfers.reload()"><AppIcon name="refresh" :size="18" /></button>
        <button type="button" class="btn btn-sm btn-secondary" :disabled="!existing.length" @click="requesting = 'draw'">Request an owner draw</button>
        <button type="button" class="btn btn-sm btn-primary" :disabled="!existing.length" @click="requesting = 'transfer'">Request a transfer</button>
      </div>
    </div>
    <StateBlock
      :loading="(transfers.loading.value || entities.loading.value || accounts.loading.value) && !transfers.data.value"
      :error="transfers.error.value ?? entities.error.value ?? accounts.error.value ?? payees.error.value ?? rules.error.value"
      :empty="rows.length === 0"
      :empty-title="statusFilter ? 'No transfers in this state' : 'No transfers yet'"
      empty-text="Rule transfers appear after a settled deposit; requests appear when you or a workflow asks for one."
      @retry="transfers.reload(); entities.reload(); accounts.reload(); payees.reload(); rules.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table" data-test="transfers-table">
          <thead>
            <tr><th>Created</th><th>From &rarr; to</th><th class="text-end">Amount</th><th>Kind</th><th>Status</th><th>Who decided</th><th class="w-1"></th></tr>
          </thead>
          <tbody>
            <tr v-for="t in rows" :key="t.id" :class="{ 'row-pending': t.status === 'PROPOSED' && !overCap(t), 'row-danger': !!overCap(t) && t.status === 'PROPOSED' }">
              <td class="small text-nowrap">
                <div>{{ relativeTime(t.created_at) }}</div>
                <div class="text-secondary">{{ formatDateTime(t.created_at) }}</div>
              </td>
              <td class="small">
                <div class="fw-semibold">{{ entityName(t.entity_id) }}</div>
                <div>{{ accountLabel(t.from_account_id) }} &rarr; {{ destination(t) }}</div>
                <div v-if="t.reason" class="text-secondary">{{ t.reason }}</div>
                <div v-if="t.error" class="text-danger">{{ t.error }}</div>
              </td>
              <td class="text-end fw-semibold text-nowrap">{{ formatMoney(t.amount) }}</td>
              <td class="small">
                <div>{{ humanize(t.character) }} &middot; {{ t.rail === 'INTERNAL' ? 'internal' : t.rail }}</div>
                <template v-if="t.origin === 'RULE'">
                  <div class="text-secondary">
                    Standing rule<span v-if="ruleText(t)">: {{ ruleText(t) }}</span>
                  </div>
                  <span v-if="t.within_rule_limits" class="pill tone-success">Within both caps: automatic</span>
                  <div v-else-if="overCap(t)" class="over-cap">
                    <span class="pill tone-danger solid"><AppIcon name="alert" :size="14" /> Over cap</span>
                    <span>{{ overCap(t) }}. One request for the full amount; it was not split.</span>
                  </div>
                </template>
                <div v-else class="text-secondary">One-off request</div>
                <div v-if="t.source_transaction_id" class="text-secondary">From deposit <span class="mono">{{ t.source_transaction_id }}</span></div>
              </td>
              <td><span class="pill" :class="transferStatusBadge[t.status]">{{ humanize(t.status) }}</span></td>
              <td class="small text-nowrap">
                <div v-if="t.requested_by"><span class="text-secondary">Requested</span> {{ t.requested_by }}</div>
                <div v-if="t.approved_by"><span class="text-secondary">Approved</span> {{ t.approved_by }}, {{ formatDateTime(t.approved_at) }}</div>
                <div v-else-if="t.within_rule_limits && t.status !== 'PROPOSED'"><span class="text-secondary">Approved</span> by the standing rule</div>
                <div v-if="t.rejected_by"><span class="text-secondary">Rejected</span> {{ t.rejected_by }}</div>
                <div v-if="t.sent_at"><span class="text-secondary">Sent</span> {{ formatDateTime(t.sent_at) }}</div>
                <div v-if="t.settled_at"><span class="text-secondary">Settled</span> {{ formatDateTime(t.settled_at) }}</div>
                <div v-if="t.status === 'PROPOSED'" class="text-secondary">Waiting for you</div>
              </td>
              <td class="text-nowrap">
                <div v-if="t.status === 'PROPOSED'" class="btn-group flex-nowrap">
                  <button type="button" class="btn btn-sm btn-primary" data-test="approve-transfer" @click="open('approve', t)">Approve&hellip;</button>
                  <button type="button" class="btn btn-sm btn-danger-quiet" @click="open('reject', t)">Reject&hellip;</button>
                </div>
                <button v-else-if="t.status === 'APPROVED'" type="button" class="btn btn-sm btn-danger-quiet" @click="open('reject', t)">Stop&hellip;</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <NameConfirmDialog
    v-if="dialog?.kind === 'approve'"
    title="Approve this transfer"
    confirm-label="Approve and send"
    variant="success"
    :busy="decide.busy.value"
    :error="decide.error.value"
    @close="dialog = null"
    @confirm="confirm"
  >
    <dl class="dl small mb-2">
      <dt>Amount</dt><dd class="fw-semibold tabular">{{ formatMoney(dialog.transfer.amount) }}</dd>
      <dt>From</dt><dd>{{ entityName(dialog.transfer.entity_id) }} &middot; {{ accountLabel(dialog.transfer.from_account_id) }}</dd>
      <dt>To</dt><dd>{{ destination(dialog.transfer) }}</dd>
      <dt>Legal character</dt><dd>{{ humanize(dialog.transfer.character) }}</dd>
      <dt>Rail</dt><dd>{{ dialog.transfer.rail }}</dd>
      <dt>Came from</dt>
      <dd>
        {{ dialog.transfer.origin === 'RULE' ? 'a standing rule' : `a request by ${dialog.transfer.requested_by ?? 'someone'}` }}<span v-if="dialog.transfer.source_transaction_id">, deposit <span class="mono">{{ dialog.transfer.source_transaction_id }}</span></span>
      </dd>
      <template v-if="dialog.transfer.reason"><dt>Reason</dt><dd>{{ dialog.transfer.reason }}</dd></template>
    </dl>
    <p class="small text-secondary mb-0">
      The server checks again before sending: verified accounts, payee cooling-off, and a signed agreement on both
      sides for money between entities. It sends the full amount once.
    </p>
  </NameConfirmDialog>

  <NameConfirmDialog
    v-if="dialog?.kind === 'reject'"
    :title="dialog.transfer.status === 'APPROVED' ? 'Stop this approved transfer?' : 'Reject this transfer?'"
    confirm-label="Reject"
    variant="danger"
    size="sm"
    :busy="decide.busy.value"
    :error="decide.error.value"
    @close="dialog = null"
    @confirm="confirm"
  >
    <p class="mb-0">
      {{ formatMoney(dialog.transfer.amount) }} to {{ destination(dialog.transfer) }} will not be sent.
    </p>
  </NameConfirmDialog>

  <TransferRequestDialog
    v-if="requesting"
    :mode="requesting"
    :entities="existing"
    :accounts="accounts.data.value ?? []"
    :payees="payees.data.value ?? []"
    @close="requesting = null"
    @requested="onRequested"
  />
</template>
