import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TOKEN_KEY } from '../src/api/client'
import {
  THEME_KEY,
  TRANSPARENCY_KEY,
  applyStoredTheme,
  reduceTransparency,
  resolveTheme,
  theme,
  toggleTheme,
  toggleTransparency,
} from '../src/lib/theme'

function mockSystem(dark: boolean) {
  const listeners: ((e: { matches: boolean }) => void)[] = []
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('dark') ? dark : false,
    media: query,
    addEventListener: (_: string, fn: (e: { matches: boolean }) => void) => listeners.push(fn),
    removeEventListener: () => {},
  }))
  window.matchMedia = globalThis.matchMedia
  return listeners
}

describe('resolveTheme', () => {
  it('uses the stored choice over the system', () => {
    expect(resolveTheme('light', true)).toBe('light')
    expect(resolveTheme('dark', false)).toBe('dark')
  })

  it('follows the system when nothing valid is stored', () => {
    expect(resolveTheme(null, true)).toBe('dark')
    expect(resolveTheme(null, false)).toBe('light')
    expect(resolveTheme('purple', true)).toBe('dark')
  })
})

describe('theme preference', () => {
  beforeEach(() => {
    localStorage.clear()
    sessionStorage.clear()
    document.documentElement.removeAttribute('data-theme')
    document.documentElement.removeAttribute('data-transparency')
  })

  it('starts from the system theme and sets data-theme', () => {
    mockSystem(true)
    applyStoredTheme()
    expect(theme.value).toBe('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
  })

  it('follows a system change until the user picks a theme', () => {
    const listeners = mockSystem(false)
    applyStoredTheme()
    expect(theme.value).toBe('light')
    listeners.forEach((fn) => fn({ matches: true }))
    expect(theme.value).toBe('dark')

    toggleTheme()
    expect(theme.value).toBe('light')
    listeners.forEach((fn) => fn({ matches: true }))
    expect(theme.value).toBe('light')
  })

  it('toggle persists the choice in localStorage and never touches the token', () => {
    mockSystem(false)
    sessionStorage.setItem(TOKEN_KEY, 'devtoken')
    applyStoredTheme()
    toggleTheme()
    expect(localStorage.getItem(THEME_KEY)).toBe('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe('devtoken')
  })
})

describe('reduce transparency', () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.removeAttribute('data-transparency')
    mockSystem(false)
  })

  it('is off by default', () => {
    applyStoredTheme()
    expect(reduceTransparency.value).toBe(false)
    expect(document.documentElement.hasAttribute('data-transparency')).toBe(false)
  })

  it('toggles the data-transparency attribute and remembers it', () => {
    applyStoredTheme()
    toggleTransparency()
    expect(reduceTransparency.value).toBe(true)
    expect(document.documentElement.getAttribute('data-transparency')).toBe('reduced')
    expect(localStorage.getItem(TRANSPARENCY_KEY)).toBe('reduced')

    document.documentElement.removeAttribute('data-transparency')
    applyStoredTheme()
    expect(document.documentElement.getAttribute('data-transparency')).toBe('reduced')

    toggleTransparency()
    expect(document.documentElement.hasAttribute('data-transparency')).toBe(false)
    expect(localStorage.getItem(TRANSPARENCY_KEY)).toBeNull()
  })
})
