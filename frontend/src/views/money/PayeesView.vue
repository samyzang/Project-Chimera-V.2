<script setup lang="ts">
// Payees mirrored read-only from each entity's bank. They are created and changed
// only in the bank's own app; the only thing set here is the intercompany link.
import { computed, ref } from 'vue'
import { api } from '../../api'
import type { Payee } from '../../api/types'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { formatDateTime } from '../../lib/format'
import { useAccounts, useEntities } from '../../lib/register'
import { DEFAULT_COOLING_OFF_DAYS, payeeReadyAt } from '../../lib/treasury'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const { entities, entityName } = useEntities()
const { accounts, byId: accountsById, label: accountLabel } = useAccounts()
const payees = useAsync(() => api.listPayees())
const rows = computed(() =>
  [...(payees.data.value ?? [])].sort(
    (a, b) => entityName(a.entity_id).localeCompare(entityName(b.entity_id)) || a.name.localeCompare(b.name),
  ),
)

const now = Date.now()
function cooling(p: Payee): { ready: boolean; until: Date } {
  const until = payeeReadyAt(p)
  return { ready: until.getTime() <= now, until }
}

const linking = ref<Payee | null>(null)
const accountId = ref('')
const link = useAction()
const notice = ref<string | null>(null)
const otherAccounts = computed(() =>
  linking.value ? (accounts.data.value ?? []).filter((a) => a.entity_id !== linking.value?.entity_id) : [],
)
function openLink(p: Payee): void {
  link.error.value = null
  accountId.value = p.linked_account_id ?? ''
  linking.value = p
}
async function confirmLink(name: string): Promise<void> {
  const p = linking.value
  if (!p) return
  const ok = await link.run(() => api.linkPayee(p.id, accountId.value, name))
  if (ok) {
    linking.value = null
    notice.value = `${p.name} linked as an account of another entity.`
    await payees.reload()
  }
}
</script>

<template>
  <div class="notice tone-info" role="note">
    <AppIcon name="info" class="notice-icon" />
    <div class="notice-content">
      <div class="notice-title">Payees are created and changed only in your bank&rsquo;s own app.</div>
      This list is a read-only copy of each entity&rsquo;s recipients at the bank. Chimera never creates or
      edits a payee, and model output never becomes one. A new payee, or one whose bank details changed,
      cools off for {{ DEFAULT_COOLING_OFF_DAYS }} days before Chimera will pay it.
    </div>
  </div>
  <div v-if="notice" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      {{ notice }}
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h3 class="panel-title">Payees <span class="text-secondary fw-normal">({{ rows.length }})</span></h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm" :disabled="payees.loading.value" @click="payees.reload()">Refresh</button>
      </div>
    </div>
    <StateBlock
      :loading="(payees.loading.value || entities.loading.value) && !payees.data.value"
      :error="payees.error.value ?? entities.error.value ?? accounts.error.value"
      :empty="rows.length === 0"
      empty-title="No payees mirrored yet"
      empty-text="Create recipients in the bank's app. They appear here after the next bank sync of a verified account."
      @retry="payees.reload(); entities.reload(); accounts.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>Entity</th><th>Payee</th><th>First seen</th><th>Details changed</th><th>Cooling-off</th><th>Intercompany link</th><th class="w-1"></th></tr>
          </thead>
          <tbody>
            <tr v-for="p in rows" :key="p.id" :class="{ 'text-secondary': !p.active }">
              <td class="small">{{ entityName(p.entity_id) }}</td>
              <td>
                <div class="fw-semibold">{{ p.name }}</div>
                <div class="small text-secondary mono">{{ p.provider_recipient_id }}</div>
                <span v-if="!p.active" class="pill tone-neutral">Removed at the bank</span>
              </td>
              <td class="small text-nowrap">{{ formatDateTime(p.first_seen_at) }}</td>
              <td class="small text-nowrap">
                <span v-if="p.details_changed_at" class="text-notice">{{ formatDateTime(p.details_changed_at) }}</span>
                <span v-else class="text-secondary">Never</span>
              </td>
              <td class="small text-nowrap">
                <span v-if="cooling(p).ready" class="pill tone-success">Ready</span>
                <template v-else>
                  <span class="pill tone-warning">Cooling off</span>
                  <div class="text-secondary">until {{ formatDateTime(cooling(p).until.toISOString()) }}</div>
                </template>
              </td>
              <td class="small">
                <template v-if="p.linked_account_id">
                  {{ entityName(accountsById.get(p.linked_account_id)?.entity_id) }} &middot; {{ accountLabel(p.linked_account_id) }}
                  <div class="text-secondary">linked by {{ p.linked_by }}</div>
                </template>
                <span v-else class="text-secondary">Not another entity</span>
              </td>
              <td>
                <button v-if="p.active" type="button" class="btn btn-sm" @click="openLink(p)">{{ p.linked_account_id ? 'Change link' : 'Link' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="panel-footer small text-secondary">
        Cooling-off is shown with the default of {{ DEFAULT_COOLING_OFF_DAYS }} days; the server&rsquo;s setting decides.
      </div>
    </StateBlock>
  </div>

  <NameConfirmDialog
    v-if="linking"
    :title="`Link ${linking.name} to another entity`"
    confirm-label="Link"
    :busy="link.busy.value"
    :error="link.error.value"
    :blocker="accountId ? null : 'Choose the account.'"
    @close="linking = null"
    @confirm="confirmLink"
  >
    <p class="small text-secondary">
      Mark this payee as the bank account of another of your entities. Money to it then counts as
      intercompany and needs a signed agreement recorded on both sides. Payments between one
      entity&rsquo;s own accounts use a standing rule instead.
    </p>
    <label class="field-label required" for="pl-acc">Account of another entity</label>
    <select id="pl-acc" v-model="accountId" class="select">
      <option value="" disabled>Choose</option>
      <option v-for="a in otherAccounts" :key="a.id" :value="a.id">{{ entityName(a.entity_id) }} &middot; {{ accountLabel(a.id) }}</option>
    </select>
    <div v-if="!otherAccounts.length" class="field-hint">No other entity has a registered account.</div>
  </NameConfirmDialog>
</template>
