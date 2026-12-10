import { ref } from 'vue'

// The theme preference is not sensitive, so it may persist in localStorage.
const THEME_KEY = 'chimera.theme'
export type Theme = 'light' | 'dark'

export const theme = ref<Theme>('light')

function apply(value: Theme): void {
  theme.value = value
  document.documentElement.setAttribute('data-bs-theme', value)
}

export function applyStoredTheme(): void {
  const stored = window.localStorage.getItem(THEME_KEY)
  apply(stored === 'dark' ? 'dark' : 'light')
}

export function toggleTheme(): void {
  const next: Theme = theme.value === 'dark' ? 'light' : 'dark'
  window.localStorage.setItem(THEME_KEY, next)
  apply(next)
}
