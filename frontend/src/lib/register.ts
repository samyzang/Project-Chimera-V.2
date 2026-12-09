// Shared loaders for the entity register and bank accounts, used to label rows
// on the Entities and Money screens.

import { computed } from 'vue'
import { api } from '../api'
import type { BankAccount, LegalEntity } from '../api/types'
import { accountLabel } from './treasury'
import { useAsync } from './useAsync'

export function useEntities() {
  const entities = useAsync(() => api.listEntities())
  const byId = computed(() => new Map((entities.data.value ?? []).map((e) => [e.id, e] as const)))
  const entityName = (id: string | null | undefined): string =>
    id ? (byId.value.get(id)?.legal_name ?? 'Unknown entity') : '—'
  /** Entities that legally exist (the ones that can hold accounts and sign agreements). */
  const existing = computed<LegalEntity[]>(() =>
    (entities.data.value ?? []).filter((e) => ['FORMED', 'ACTIVE', 'DISSOLVING'].includes(e.status)),
  )
  return { entities, byId, entityName, existing }
}

export function useAccounts() {
  const accounts = useAsync(() => api.listAccounts())
  const byId = computed(() => new Map((accounts.data.value ?? []).map((a) => [a.id, a] as const)))
  const label = (id: string | null | undefined): string => (id ? accountLabel(byId.value.get(id)) : '—')
  const ofEntity = (entityId: string): BankAccount[] =>
    (accounts.data.value ?? []).filter((a) => a.entity_id === entityId)
  return { accounts, byId, label, ofEntity }
}
