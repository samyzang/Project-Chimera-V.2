import { ref } from 'vue'

// Every decision on entities and money is recorded with the deciding human's
// name. The last name used is remembered for this tab only (sessionStorage),
// so it is prefilled but still shown and editable on every decision.
const KEY = 'chimera.operatorName'

export const operatorName = ref<string>(window.sessionStorage.getItem(KEY) ?? '')

export function rememberOperator(name: string): void {
  const trimmed = name.trim()
  if (!trimmed) return
  operatorName.value = trimmed
  window.sessionStorage.setItem(KEY, trimmed)
}
