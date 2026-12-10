<script setup lang="ts">
// Filings and renewals each entity owes. An overdue one blocks bids from that entity.
import { computed, ref, watch } from 'vue'
import { api } from '../../api'
import type { ComplianceDeadline } from '../../api/types'
import NameConfirmDialog from '../../components/NameConfirmDialog.vue'
import StateBlock from '../../components/StateBlock.vue'
import { daysUntil, formatDate, formatDateTime, kindLabel, utcToday } from '../../lib/format'
import { useEntities } from '../../lib/register'
import { useAction, useAsync } from '../../lib/useAsync'
import AppIcon from '../../components/AppIcon.vue'

const entityFilter = ref('')
const showDone = ref(false)
const { entities, entityName } = useEntities()

const deadlines = useAsync(() =>
  api.listDeadlines({ entity_id: entityFilter.value || undefined, open_only: !showDone.value }),
)
watch([entityFilter, showDone], () => void deadlines.reload())

const today = utcToday()
const isOverdue = (d: ComplianceDeadline): boolean => !d.done_at && d.due_date < today
const rows = computed(() =>
  [...(deadlines.data.value ?? [])].sort(
    (a, b) => Number(isOverdue(b)) - Number(isOverdue(a)) || a.due_date.localeCompare(b.due_date),
  ),
)
const overdue = computed(() => rows.value.filter(isOverdue))
const blockedEntities = computed(() => [...new Set(overdue.value.map((d) => entityName(d.entity_id)))])

function dueLabel(d: ComplianceDeadline): string {
  if (d.done_at) return 'Done'
  const days = daysUntil(d.due_date, today)
  if (days < 0) return `${-days} day${days === -1 ? '' : 's'} overdue`
  if (days === 0) return 'Due today'
  return `in ${days} day${days === 1 ? '' : 's'}`
}

const marking = ref<ComplianceDeadline | null>(null)
const action = useAction()
const notice = ref<string | null>(null)

async function markDone(name: string): Promise<void> {
  const d = marking.value
  if (!d) return
  const ok = await action.run(() => api.markDeadlineDone(d.id, name))
  if (ok) {
    notice.value = `${kindLabel(d.kind)} for ${entityName(d.entity_id)} marked done by ${name}. The next one is scheduled.`
    marking.value = null
    await deadlines.reload()
  }
}
function openMark(d: ComplianceDeadline): void {
  action.error.value = null
  marking.value = d
}
</script>

<template>
  <div v-if="overdue.length" class="notice tone-danger" role="alert" data-test="overdue-alert">
    <AppIcon name="alert" class="notice-icon" />
    <div class="notice-content">
      <div class="notice-title">
        {{ overdue.length }} overdue deadline{{ overdue.length === 1 ? '' : 's' }}: bids blocked from {{ blockedEntities.join(', ') }}
      </div>
      An overdue filing takes the entity out of good standing, and Chimera will not bid, quote or sign from it
      until you file and mark the deadline done.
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
      <h3 class="panel-title">Compliance calendar</h3>
      <div class="panel-actions d-flex gap-2 align-items-center">
        <select v-model="entityFilter" class="select input-sm w-auto" aria-label="Entity">
          <option value="">All entities</option>
          <option v-for="e in entities.data.value ?? []" :key="e.id" :value="e.id">{{ e.legal_name }}</option>
        </select>
        <label class="check switch mb-0 small">
          <input v-model="showDone" type="checkbox" class="check-input" />
          <span class="check-label">Show done</span>
        </label>
      </div>
    </div>
    <StateBlock
      :loading="deadlines.loading.value && !deadlines.data.value"
      :error="deadlines.error.value"
      :empty="rows.length === 0"
      empty-title="No open deadlines"
      empty-text="Deadlines are scheduled for each active entity: annual reports, franchise tax, agent renewals, returns and SAM renewal."
      @retry="deadlines.reload()"
    >
      <div class="panel-sheet table-scroll">
        <table class="data-table" data-test="deadline-table">
          <thead>
            <tr><th>Due</th><th>What</th><th>Entity</th><th>Where</th><th>Source</th><th class="w-1"></th></tr>
          </thead>
          <tbody>
            <tr v-for="d in rows" :key="d.id" :class="{ 'table-danger': isOverdue(d) }">
              <td class="text-nowrap">
                <div class="fw-semibold">{{ formatDate(d.due_date) }}</div>
                <span v-if="isOverdue(d)" class="pill tone-danger solid">{{ dueLabel(d) }}</span>
                <span v-else-if="d.done_at" class="pill tone-success" :title="`By ${d.done_by} ${formatDateTime(d.done_at)}`">Done</span>
                <span v-else class="small text-secondary">{{ dueLabel(d) }}</span>
              </td>
              <td>
                <div class="fw-semibold">{{ kindLabel(d.kind) }}</div>
                <div v-if="d.description" class="small text-secondary">{{ d.description }}</div>
              </td>
              <td class="small">{{ entityName(d.entity_id) }}</td>
              <td class="small">{{ d.jurisdiction }}</td>
              <td class="small text-secondary" style="max-width: 16rem">{{ d.source }}</td>
              <td>
                <button v-if="!d.done_at" type="button" class="btn btn-sm" :class="isOverdue(d) ? 'btn-danger-quiet' : ''" @click="openMark(d)">Mark done</button>
                <span v-else class="small text-secondary text-nowrap">by {{ d.done_by }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>
  </div>

  <NameConfirmDialog
    v-if="marking"
    :title="`Mark done: ${kindLabel(marking.kind)}`"
    confirm-label="Mark done"
    :busy="action.busy.value"
    :error="action.error.value"
    name-hint="Recorded as the person who filed it."
    @close="marking = null"
    @confirm="markDone"
  >
    <p class="mb-1">{{ entityName(marking.entity_id) }} &middot; {{ marking.jurisdiction }} &middot; due {{ formatDate(marking.due_date) }}</p>
    <p class="small text-secondary mb-0">
      Mark it done only after you filed or paid it yourself and it was accepted. The next occurrence is scheduled.
    </p>
  </NameConfirmDialog>
</template>
