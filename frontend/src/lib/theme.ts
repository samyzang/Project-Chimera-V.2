import { ref } from 'vue'

// Display preferences. They are not sensitive, so they persist in localStorage.
// The theme follows the system until the user picks one with the toggle.
// "Reduce transparency" turns every glass surface opaque; the system setting
// (prefers-reduced-transparency) does the same in CSS without this switch.
export const THEME_KEY = 'chimera.theme'
export const TRANSPARENCY_KEY = 'chimera.transparency'
export type Theme = 'light' | 'dark'

export const theme = ref<Theme>('light')
export const reduceTransparency = ref(false)

/** The stored choice wins; without one, the system preference decides. */
export function resolveTheme(stored: string | null, systemPrefersDark: boolean): Theme {
  if (stored === 'dark' || stored === 'light') return stored
  return systemPrefersDark ? 'dark' : 'light'
}

function systemPrefersDark(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches
}

function apply(value: Theme): void {
  theme.value = value
  document.documentElement.setAttribute('data-theme', value)
}

function applyTransparency(reduced: boolean): void {
  reduceTransparency.value = reduced
  if (reduced) document.documentElement.setAttribute('data-transparency', 'reduced')
  else document.documentElement.removeAttribute('data-transparency')
}

export function applyStoredTheme(): void {
  apply(resolveTheme(window.localStorage.getItem(THEME_KEY), systemPrefersDark()))
  applyTransparency(window.localStorage.getItem(TRANSPARENCY_KEY) === 'reduced')
  if (typeof window.matchMedia === 'function') {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', (event) => {
      if (!window.localStorage.getItem(THEME_KEY)) apply(event.matches ? 'dark' : 'light')
    })
  }
}

export function toggleTheme(): void {
  const next: Theme = theme.value === 'dark' ? 'light' : 'dark'
  window.localStorage.setItem(THEME_KEY, next)
  apply(next)
}

export function toggleTransparency(): void {
  const next = !reduceTransparency.value
  if (next) window.localStorage.setItem(TRANSPARENCY_KEY, 'reduced')
  else window.localStorage.removeItem(TRANSPARENCY_KEY)
  applyTransparency(next)
}
