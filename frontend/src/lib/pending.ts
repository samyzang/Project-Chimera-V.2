import { ref } from 'vue'
import { api } from '../api'

/** Count of pending approvals for the nav badge; null until known. */
export const pendingCount = ref<number | null>(null)

export async function refreshPendingCount(): Promise<void> {
  try {
    const list = await api.listApprovals({ status: 'PENDING', limit: 500 })
    pendingCount.value = list.items.length
  } catch {
    pendingCount.value = null
  }
}
