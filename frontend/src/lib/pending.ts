import { ref } from 'vue'
import { api } from '../api'

/** Count of pending approvals for the nav badge; null until known. */
export const pendingCount = ref<number | null>(null)

/** Count of flagged (unexpected) bank transactions for the nav badge; null until known. */
export const flagCount = ref<number | null>(null)

export async function refreshPendingCount(): Promise<void> {
  try {
    const list = await api.listApprovals({ status: 'PENDING', limit: 500 })
    pendingCount.value = list.items.length
  } catch {
    pendingCount.value = null
  }
}

export async function refreshFlagCount(): Promise<void> {
  try {
    flagCount.value = (await api.listFlags()).length
  } catch {
    flagCount.value = null
  }
}
