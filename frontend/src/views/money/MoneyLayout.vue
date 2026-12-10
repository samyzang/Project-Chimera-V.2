<script setup lang="ts">
// Money: each entity's own bank accounts, payees mirrored from the bank, standing
// rules and transfers. Unexpected bank activity is shown above every tab.
import { computed } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import { api } from '../../api'
import { formatDateTime } from '../../lib/format'
import { formatMoney } from '../../lib/money'
import { flagCount } from '../../lib/pending'
import { useEntities } from '../../lib/register'
import { useAsync } from '../../lib/useAsync'

const tabs = [
  { to: '/money', label: 'Accounts', exact: true },
  { to: '/money/payees', label: 'Payees', exact: false },
  { to: '/money/rules', label: 'Transfer rules', exact: false },
  { to: '/money/transfers', label: 'Transfers', exact: false },
]

const flags = useAsync(async () => {
  const list = await api.listFlags()
  flagCount.value = list.length
  return list
})
const { entityName } = useEntities()
const rows = computed(() => flags.data.value ?? [])
</script>

<template>
  <div class="page-header d-print-none">
    <div class="container-xl">
      <h2 class="page-title">Money</h2>
      <div class="text-secondary mt-1">
        Each entity&rsquo;s own accounts and the money moving between them. Chimera moves money on its own
        only between one entity&rsquo;s own accounts, under a rule you approved, within its caps.
      </div>
      <ul class="nav nav-tabs mt-3 border-bottom-0">
        <li v-for="t in tabs" :key="t.to" class="nav-item">
          <RouterLink :to="t.to" class="nav-link" :active-class="t.exact ? '' : 'active'" exact-active-class="active">{{ t.label }}</RouterLink>
        </li>
      </ul>
    </div>
  </div>
  <div class="page-body mt-0">
    <div class="container-xl">
      <div v-if="flags.error.value" class="alert alert-warning" role="alert">
        Could not check for unexpected bank activity: {{ flags.error.value }}
        <button type="button" class="btn btn-sm ms-2" @click="flags.reload()">Retry</button>
      </div>
      <div v-else-if="rows.length" class="card border-danger mb-3" data-test="bank-flags">
        <div class="card-header bg-red-lt">
          <h3 class="card-title text-red">
            {{ rows.length }} bank transaction{{ rows.length === 1 ? '' : 's' }} Chimera did not make
          </h3>
          <div class="card-actions">
            <button type="button" class="btn btn-sm" :disabled="flags.loading.value" @click="flags.reload()">Refresh</button>
          </div>
        </div>
        <div class="card-body py-2 small">
          Check each one in your bank&rsquo;s own app now. If you did not make it either, call the bank from a
          number you already trust. Chimera does not act on these.
        </div>
        <div class="table-responsive">
          <table class="table table-sm card-table table-vcenter">
            <thead>
              <tr><th>Posted</th><th>Entity</th><th class="text-end">Amount</th><th>Counterparty</th><th>Why flagged</th><th>Bank status</th></tr>
            </thead>
            <tbody>
              <tr v-for="f in rows" :key="f.id">
                <td class="text-nowrap small">{{ formatDateTime(f.posted_at) }}</td>
                <td class="small">{{ entityName(f.entity_id) }}</td>
                <td class="text-end fw-semibold text-nowrap" :class="f.amount.trim().startsWith('-') ? 'text-red' : ''">{{ formatMoney(f.amount) }}</td>
                <td class="small">{{ f.counterparty_name ?? 'Unnamed' }}<span v-if="f.kind" class="text-secondary"> &middot; {{ f.kind }}</span></td>
                <td class="small">{{ f.flag_reason ?? '—' }}</td>
                <td class="small text-secondary">{{ f.status }} <span class="mono">{{ f.external_id }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <RouterView />
    </div>
  </div>
</template>
