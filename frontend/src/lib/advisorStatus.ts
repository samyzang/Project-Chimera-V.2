// Today's advisor budget, shared by the Advisor header strip and its tabs, so a
// run or a question started in one tab updates the figures in the header.

import { ref } from 'vue'
import { api } from '../api'
import { advisorErrorMessage, isAdvisorOff } from './advisor'
import { useAsync } from './useAsync'

const budget = useAsync(() => api.getAdvisorBudget(), { immediate: false })
/** Set when an advisor endpoint answered 503 "the advisor is off". */
const offByServer = ref(false)

export function useAdvisorBudget() {
  return { budget, offByServer }
}

export function refreshAdvisorBudget(): void {
  void budget.reload()
}

/**
 * Like useAction, with advisor error copy: a 503 marks the advisor as off (the
 * header then shows how to switch it on) and a 409 explains the daily cap.
 */
export function useAdvisorAction() {
  const busy = ref(false)
  const error = ref<string | null>(null)

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    busy.value = true
    error.value = null
    try {
      await action()
      return true
    } catch (err) {
      if (isAdvisorOff(err)) offByServer.value = true
      error.value = advisorErrorMessage(err)
      refreshAdvisorBudget()
      return false
    } finally {
      busy.value = false
    }
  }

  return { busy, error, run }
}
