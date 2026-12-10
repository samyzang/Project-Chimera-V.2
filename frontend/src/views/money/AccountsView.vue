<script setup lang="ts">
// Bank accounts the user opened for each entity. Chimera never opens one and
// never holds a token: an account names the environment variable with its token.
import { computed, reactive, ref } from 'vue'
import { api } from '../../api'
import type { AccountIn, BankAccount } from '../../api/types'
import { ACCOUNT_PURPOSES, BANK_PROVIDERS } from '../../api/types'
import ModalDialog from '../../components/ModalDialog.vue'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { formatDateTime, humanize } from '../../lib/format'
import { useEntities } from '../../lib/register'
import { tokenEnvProblem } from '../../lib/treasury'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const { entities, entityName, existing } = useEntities()
const accounts = useAsync(() => api.listAccounts())
const rows = computed(() =>
  [...(accounts.data.value ?? [])].sort((a, b) => entityName(a.entity_id).localeCompare(entityName(b.entity_id))),
)
const notice = ref<string | null>(null)

// --- register -----------------------------------------------------------------
const registering = ref(false)
const form = reactive({
  entity_id: '',
  provider: 'MERCURY' as AccountIn['provider'],
  purpose: 'OPERATING' as AccountIn['purpose'],
  external_account_id: '',
  last4: '',
  token_env: '',
})
const register = useAction()
const mercury = computed(() => form.provider === 'MERCURY')
const tokenProblem = computed(() => tokenEnvProblem(form.token_env, { required: mercury.value }))
const problems = computed(() => {
  const p: string[] = []
  if (!form.entity_id) p.push('Choose the entity that owns the account.')
  if (mercury.value && !form.external_account_id.trim()) p.push('A Mercury account needs its account id.')
  if (form.last4 && !/^[0-9]{4}$/.test(form.last4)) p.push('Last 4 digits: exactly four digits.')
  if (tokenProblem.value) p.push(tokenProblem.value)
  return p
})
function openRegister(): void {
  register.error.value = null
  Object.assign(form, { entity_id: '', provider: 'MERCURY', purpose: 'OPERATING', external_account_id: '', last4: '', token_env: '' })
  registering.value = true
}
async function submitRegister(): Promise<void> {
  if (problems.value.length) return
  const ok = await register.run(() =>
    api.registerAccount({
      entity_id: form.entity_id,
      provider: form.provider,
      purpose: form.purpose,
      external_account_id: form.external_account_id.trim() || null,
      last4: form.last4 || null,
      token_env: form.token_env.trim() || null,
    }),
  )
  if (ok) {
    registering.value = false
    notice.value = `Account registered for ${entityName(form.entity_id)}. Verify it before Chimera uses it.`
    await accounts.reload()
  }
}

// --- verify -------------------------------------------------------------------
const verifying = ref<BankAccount | null>(null)
const verify = useAction()
function openVerify(a: BankAccount): void {
  verify.error.value = null
  verifying.value = a
}
async function confirmVerify(name: string): Promise<void> {
  const a = verifying.value
  if (!a) return
  const ok = await verify.run(() => api.verifyAccount(a.id, name))
  if (ok) {
    verifying.value = null
    notice.value = `Account verified by ${name}.`
    await accounts.reload()
  }
}
</script>

<template>
  <div v-if="notice" class="notice tone-success" role="status">
    <AppIcon name="check" class="notice-icon" />
    <div class="notice-content">
      {{ notice }}
    </div>
    <button type="button" class="btn btn-quiet btn-icon btn-sm" aria-label="Dismiss message" data-tip="Dismiss" @click="notice = null"><AppIcon name="close" :size="16" /></button>
  </div>

  <div class="panel glass-panel">
    <div class="panel-header">
      <h3 class="panel-title">Bank accounts</h3>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm btn-primary" :disabled="!existing.length" @click="openRegister">Register an account you opened</button>
      </div>
    </div>
    <div class="panel-body small text-secondary py-2">
      You open each account yourself in the bank&rsquo;s app, including the identity checks. Each entity has its
      own accounts and its own token; Chimera only reads the token from the environment variable you name.
    </div>
    <StateBlock
      :loading="(accounts.loading.value || entities.loading.value) && !accounts.data.value"
      :error="accounts.error.value ?? entities.error.value"
      :empty="rows.length === 0"
      empty-title="No bank accounts"
      :empty-text="existing.length ? 'Open one in your bank, then register it here.' : 'Add an entity to the register first.'"
      @retry="accounts.reload(); entities.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table" data-test="accounts-table">
          <thead>
            <tr><th>Entity</th><th>Purpose</th><th>Bank</th><th>Account</th><th>Token variable</th><th>Verified</th><th class="w-1"></th></tr>
          </thead>
          <tbody>
            <tr v-for="a in rows" :key="a.id">
              <td class="fw-semibold">{{ entityName(a.entity_id) }}</td>
              <td>{{ humanize(a.purpose) }}</td>
              <td class="small">{{ a.provider === 'MERCURY' ? 'Mercury (API)' : 'Manual (no API)' }}</td>
              <td class="small">
                <span v-if="a.last4" class="mono">····{{ a.last4 }}</span>
                <div v-if="a.external_account_id" class="text-secondary mono small">{{ a.external_account_id }}</div>
              </td>
              <td><span v-if="a.token_env" class="mono">{{ a.token_env }}</span><span v-else class="text-secondary">—</span></td>
              <td class="small">
                <template v-if="a.verified_at">
                  <span class="pill tone-success">Verified</span>
                  <div class="text-secondary">{{ a.verified_by }}, {{ formatDateTime(a.verified_at) }}</div>
                </template>
                <span v-else class="pill tone-warning" title="Chimera does not use an unverified account">Not verified</span>
              </td>
              <td>
                <button v-if="!a.verified_at" type="button" class="btn btn-sm btn-secondary" @click="openVerify(a)">Verify</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <ModalDialog v-if="registering" title="Register a bank account" size="lg" @close="registering = false">
    <form id="acct-form" @submit.prevent="submitRegister">
      <div class="row g-3">
        <div class="col-md-6">
          <label class="field-label required" for="ac-e">Entity</label>
          <select id="ac-e" v-model="form.entity_id" class="select">
            <option value="" disabled>Choose the owner</option>
            <option v-for="e in existing" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
          </select>
        </div>
        <div class="col-md-3">
          <label class="field-label" for="ac-p">Bank</label>
          <select id="ac-p" v-model="form.provider" class="select">
            <option v-for="p in BANK_PROVIDERS" :key="p" :value="p">{{ p === 'MERCURY' ? 'Mercury (API)' : 'Manual (no API)' }}</option>
          </select>
        </div>
        <div class="col-md-3">
          <label class="field-label" for="ac-u">Purpose</label>
          <select id="ac-u" v-model="form.purpose" class="select">
            <option v-for="p in ACCOUNT_PURPOSES" :key="p" :value="p">{{ humanize(p) }}</option>
          </select>
        </div>
        <div class="col-md-8">
          <label class="field-label" :class="{ required: mercury }" for="ac-x">Account id at the bank</label>
          <input id="ac-x" v-model="form.external_account_id" class="input mono" maxlength="255" autocomplete="off" />
          <div class="field-hint">The bank&rsquo;s id for the account, not the account number.</div>
        </div>
        <div class="col-md-4">
          <label class="field-label" for="ac-l">Last 4</label>
          <input id="ac-l" v-model="form.last4" class="input mono" maxlength="4" inputmode="numeric" autocomplete="off" />
        </div>
        <div class="col-md-8">
          <label class="field-label" :class="{ required: mercury }" for="ac-t">Token variable name</label>
          <input
            id="ac-t"
            v-model="form.token_env"
            class="input mono"
            :class="{ 'is-invalid': form.token_env && tokenProblem }"
            placeholder="MERCURY_TOKEN_ACME"
            maxlength="128"
            autocomplete="off"
            spellcheck="false"
            data-test="token-env"
          />
          <div v-if="form.token_env && tokenProblem" class="field-error">{{ tokenProblem }}</div>
        </div>
        <div class="col-12">
          <div class="notice tone-info mb-0 small">
            <AppIcon name="info" class="notice-icon" />
            <div class="notice-content">
              <strong>Enter a variable name, never a token.</strong> Put the entity&rsquo;s own bank token in the
              server&rsquo;s environment (.env) under a name like <span class="mono">MERCURY_TOKEN_ACME</span>, and
              enter only that name here. Use a read-only token for syncing; for transfers, a custom token with no
              recipient-management scope and an IP allowlist.
            </div>
          </div>
        </div>
      </div>
      <div v-if="register.error.value" class="notice tone-danger mt-3 mb-0" role="alert"><AppIcon name="alert" class="notice-icon" /><div class="notice-content">{{ register.error.value }}</div></div>
    </form>
    <template #footer>
      <span v-if="problems.length && (form.entity_id || form.token_env)" class="small text-secondary me-auto">{{ problems[0] }}</span>
      <button type="button" class="btn" @click="registering = false">Cancel</button>
      <button type="submit" form="acct-form" class="btn btn-primary" :disabled="problems.length > 0 || register.busy.value">Register account</button>
    </template>
  </ModalDialog>

  <NameConfirmDialog
    v-if="verifying"
    title="Verify this account"
    confirm-label="It is the entity's own: verify"
    variant="success"
    :busy="verify.busy.value"
    :error="verify.error.value"
    name-hint="Recorded as the person who checked the account."
    @close="verifying = null"
    @confirm="confirmVerify"
  >
    <p class="mb-2">In the bank&rsquo;s app, check that:</p>
    <ul class="small mb-0">
      <li>the account holder is <strong>{{ entityName(verifying.entity_id) }}</strong>, not you personally or another entity;</li>
      <li v-if="verifying.last4">the account number ends in <span class="mono">{{ verifying.last4 }}</span>;</li>
      <li v-if="verifying.token_env">the token in <span class="mono">{{ verifying.token_env }}</span> belongs to this entity and sees only its accounts.</li>
    </ul>
  </NameConfirmDialog>
</template>
