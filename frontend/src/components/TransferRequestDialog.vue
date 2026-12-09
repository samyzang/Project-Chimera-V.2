<script setup lang="ts">
// Request a one-off transfer or an owner draw. Either one waits as PROPOSED for
// a fresh approval; requesting never moves money.
import { computed, reactive } from 'vue'
import { api } from '../api'
import type { BankAccount, LegalEntity, Payee, PaymentRail, Transfer, TransferCharacter } from '../api/types'
import { humanize } from '../lib/format'
import { moneyInputProblem, normalizeMoneyInput } from '../lib/money'
import { accountLabel } from '../lib/treasury'
import { useAction } from '../lib/useAsync'
import NameConfirmDialog from './NameConfirmDialog.vue'

const props = defineProps<{
  mode: 'transfer' | 'draw'
  entities: LegalEntity[]
  accounts: BankAccount[]
  payees: Payee[]
}>()
const emit = defineEmits<{ close: []; requested: [transfer: Transfer] }>()

/** Owner draws have their own endpoint; every other character can be requested here. */
const CHARACTERS: TransferCharacter[] = ['OWN_ACCOUNT', 'INTERCOMPANY', 'THIRD_PARTY', 'TAX_PAYMENT', 'PAYROLL']
const RAILS: PaymentRail[] = ['ACH', 'RTP', 'INTERNAL']

const form = reactive({
  entity_id: '',
  from_account_id: '',
  destination: 'payee' as 'account' | 'payee',
  to_account_id: '',
  payee_id: '',
  amount: '',
  character: 'THIRD_PARTY' as TransferCharacter,
  rail: 'ACH' as PaymentRail,
  reason: '',
})
const entityName = (id: string): string => props.entities.find((e) => e.id === id)?.legal_name ?? 'Unknown entity'
const sources = computed(() => props.accounts.filter((a) => a.entity_id === form.entity_id))
const targets = computed(() => props.accounts.filter((a) => a.id !== form.from_account_id))
const payeesOfEntity = computed(() =>
  props.payees.filter(
    (p) => p.entity_id === form.entity_id && p.active && (props.mode === 'transfer' || !p.linked_account_id),
  ),
)

function onEntityChange(): void {
  form.from_account_id = ''
  form.to_account_id = ''
  form.payee_id = ''
}

const problem = computed(() => {
  if (!form.entity_id) return 'Choose the paying entity.'
  if (!form.from_account_id) return 'Choose the source account.'
  if (props.mode === 'draw' || form.destination === 'payee') {
    if (!form.payee_id) return 'Choose the payee.'
  } else if (!form.to_account_id) return 'Choose the destination account.'
  const money = moneyInputProblem(form.amount)
  if (money) return money
  return null
})

const action = useAction()
async function submit(name: string): Promise<void> {
  if (problem.value) return
  let created: Transfer | null = null
  const ok = await action.run(async () => {
    const common = {
      entity_id: form.entity_id,
      from_account_id: form.from_account_id,
      amount: normalizeMoneyInput(form.amount),
      rail: form.rail,
      requested_by: name,
      reason: form.reason.trim() || null,
    }
    created = props.mode === 'draw'
      ? await api.requestOwnerDraw({ ...common, payee_id: form.payee_id })
      : await api.requestTransfer({
          ...common,
          character: form.character,
          to_account_id: form.destination === 'account' ? form.to_account_id : null,
          payee_id: form.destination === 'payee' ? form.payee_id : null,
        })
  })
  if (ok && created) emit('requested', created)
}
</script>

<template>
  <NameConfirmDialog
    :title="mode === 'draw' ? 'Request an owner draw' : 'Request a one-off transfer'"
    confirm-label="Request (needs approval)"
    size="lg"
    :busy="action.busy.value"
    :error="action.error.value"
    :blocker="problem"
    name-hint="Recorded as the person who requested it."
    @close="emit('close')"
    @confirm="submit"
  >
    <p class="small text-secondary">
      <template v-if="mode === 'draw'">
        A distribution from one entity to you, paid to a payee you created in that entity&rsquo;s bank for your
        own account. S-corp owner pay runs through payroll, not as a draw.
      </template>
      <template v-else>
        Money to another entity, a third party, a tax authority or payroll. It is recorded as proposed and
        moves only after someone approves it.
      </template>
      Chimera never sends wires; send those in the bank&rsquo;s app.
    </p>
    <div class="row g-3">
      <div class="col-md-6">
        <label class="form-label required" for="tr-e">Paying entity</label>
        <select id="tr-e" v-model="form.entity_id" class="form-select" @change="onEntityChange">
          <option value="" disabled>Choose</option>
          <option v-for="e in entities" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
        </select>
      </div>
      <div class="col-md-6">
        <label class="form-label required" for="tr-f">From account</label>
        <select id="tr-f" v-model="form.from_account_id" class="form-select" :disabled="!form.entity_id">
          <option value="" disabled>Choose</option>
          <option v-for="a in sources" :key="a.id" :value="a.id">{{ accountLabel(a) }}{{ a.verified_at ? '' : ' (not verified)' }}</option>
        </select>
      </div>

      <div v-if="mode === 'transfer'" class="col-12">
        <div class="btn-group" role="group" aria-label="Destination">
          <input id="tr-dp" v-model="form.destination" type="radio" class="btn-check" value="payee" />
          <label for="tr-dp" class="btn btn-sm">To a payee at the bank</label>
          <input id="tr-da" v-model="form.destination" type="radio" class="btn-check" value="account" />
          <label for="tr-da" class="btn btn-sm">To a registered account</label>
        </div>
      </div>
      <div v-if="mode === 'draw' || form.destination === 'payee'" class="col-md-6">
        <label class="form-label required" for="tr-p">Payee</label>
        <select id="tr-p" v-model="form.payee_id" class="form-select" :disabled="!form.entity_id">
          <option value="" disabled>Choose</option>
          <option v-for="p in payeesOfEntity" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
        <div v-if="form.entity_id && !payeesOfEntity.length" class="form-hint">
          No payee for this entity. Create it in the bank&rsquo;s app; Chimera cannot.
        </div>
      </div>
      <div v-else class="col-md-6">
        <label class="form-label required" for="tr-t">To account</label>
        <select id="tr-t" v-model="form.to_account_id" class="form-select" :disabled="!form.from_account_id">
          <option value="" disabled>Choose</option>
          <option v-for="a in targets" :key="a.id" :value="a.id">{{ entityName(a.entity_id) }} &middot; {{ accountLabel(a) }}</option>
        </select>
      </div>
      <div class="col-md-3">
        <label class="form-label required" for="tr-a">Amount (USD)</label>
        <input id="tr-a" v-model="form.amount" class="form-control" inputmode="decimal" placeholder="1500.00" />
      </div>
      <div class="col-md-3">
        <label class="form-label" for="tr-r">Rail</label>
        <select id="tr-r" v-model="form.rail" class="form-select">
          <option v-for="r in RAILS" :key="r" :value="r">{{ r === 'INTERNAL' ? 'Internal (same bank)' : r }}</option>
          <option value="WIRE" disabled>Wire (send it in the bank)</option>
        </select>
      </div>
      <div v-if="mode === 'transfer'" class="col-md-6">
        <label class="form-label" for="tr-c">Legal character</label>
        <select id="tr-c" v-model="form.character" class="form-select">
          <option v-for="c in CHARACTERS" :key="c" :value="c">{{ humanize(c) }}</option>
        </select>
        <div class="form-hint">Money to another of your entities must be intercompany, with a signed agreement on both sides.</div>
      </div>
      <div class="col-12">
        <label class="form-label" for="tr-why">Reason</label>
        <input id="tr-why" v-model="form.reason" class="form-control" maxlength="2000" placeholder="What it is for, for the record" />
      </div>
    </div>
  </NameConfirmDialog>
</template>
