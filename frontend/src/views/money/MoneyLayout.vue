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
import AppIcon from '../../components/AppIcon.vue'
import UiNotice from '../../components/UiNotice.vue'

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
  <header class="page-head mb-3">
    <div class="page-head-text">
      <h1 class="page-title">Money</h1>
      <p class="page-lede">
        Each entity&rsquo;s own accounts and the money moving between them. Chimera moves money on its own
        only between one entity&rsquo;s own accounts, under a rule you approved, within its caps.
      </p>
    </div>
  </header>
  <nav aria-label="Money sections">
    <ul class="tabs glass-panel">
      <li v-for="t in tabs" :key="t.to">
        <RouterLink :to="t.to" class="tab" :active-class="t.exact ? '' : 'active'" exact-active-class="active">{{ t.label }}</RouterLink>
      </li>
    </ul>
  </nav>

  <UiNotice v-if="flags.error.value" tone="warning" role="alert">
    Could not check for unexpected bank activity: {{ flags.error.value }}
    <template #action>
      <button type="button" class="btn btn-sm btn-secondary" @click="flags.reload()">Try again</button>
    </template>
  </UiNotice>
  <section v-else-if="rows.length" class="panel glass-panel flag-panel" data-test="bank-flags" aria-labelledby="flags-title">
    <div class="panel-header band tone-danger">
      <AppIcon name="flag" class="text-danger" />
      <h2 id="flags-title" class="panel-title text-danger">
        {{ rows.length }} bank transaction{{ rows.length === 1 ? '' : 's' }} Chimera did not make
      </h2>
      <div class="panel-actions">
        <button type="button" class="btn btn-sm btn-secondary" :disabled="flags.loading.value" @click="flags.reload()">Refresh</button>
      </div>
    </div>
    <div class="panel-body py-2 small">
      Check each one in your bank&rsquo;s own app now. If you did not make it either, call the bank from a
      number you already trust. Chimera does not act on these.
    </div>
    <div class="panel-sheet table-scroll" tabindex="0" role="region" aria-labelledby="flags-title">
      <table class="data-table">
        <thead>
          <tr><th>Posted</th><th>Entity</th><th class="text-end">Amount</th><th>Counterparty</th><th>Why flagged</th><th>Bank status</th></tr>
        </thead>
        <tbody>
          <tr v-for="f in rows" :key="f.id" class="row-danger">
            <td class="text-nowrap">{{ formatDateTime(f.posted_at) }}</td>
            <td>{{ entityName(f.entity_id) }}</td>
            <td class="text-end fw-semibold text-nowrap" :class="f.amount.trim().startsWith('-') ? 'text-danger' : ''">{{ formatMoney(f.amount) }}</td>
            <td>{{ f.counterparty_name ?? 'Unnamed' }}<span v-if="f.kind" class="text-secondary"> &middot; {{ f.kind }}</span></td>
            <td>{{ f.flag_reason ?? '—' }}</td>
            <td class="text-secondary">{{ f.status }} <span class="mono">{{ f.external_id }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
  <RouterView />
</template>
