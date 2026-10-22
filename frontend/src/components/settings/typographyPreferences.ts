import { useSyncExternalStore } from 'react'

export const TYPOGRAPHY_STORAGE_KEY = 'vestry-typography'
export const fontOptions = [
  { value: 'inter', label: 'Inter (Default)' },
  { value: 'rounded', label: 'SF Pro Rounded' },
] as const
export const weightOptions = [
  { value: '-100', label: 'Lighter' },
  { value: '0', label: 'Default' },
  { value: '15', label: 'Slightly heavier' },
  { value: '30', label: 'Heavier' },
] as const
export type TypographyPreferences = { font: 'inter' | 'rounded'; weight: string }
const defaults: TypographyPreferences = { font: 'inter', weight: '0' }
let current = defaults
const listeners = new Set<() => void>()

export function parseTypography(raw: string | null): TypographyPreferences {
  try {
    const value = JSON.parse(raw ?? '{}')
    const weight = value?.weight === '50' ? '15' : value?.weight === '100' ? '30' : value?.weight
    return {
      font: value?.font === 'rounded' ? 'rounded' : 'inter',
      weight: weightOptions.some((option) => option.value === weight) ? weight : '0',
    }
  } catch {
    return defaults
  }
}

function apply(value: TypographyPreferences) {
  current = value
  document.documentElement.dataset.font = value.font
  document.documentElement.style.setProperty('--vestry-font-weight-offset', value.weight)
  for (const listener of listeners) listener()
}

export function initializeTypography() {
  try {
    apply(parseTypography(localStorage.getItem(TYPOGRAPHY_STORAGE_KEY)))
  } catch {
    apply(defaults)
  }
  const sync = (event: StorageEvent) => {
    if (event.key === TYPOGRAPHY_STORAGE_KEY || event.key === null) {
      apply(parseTypography(event.newValue))
    }
  }
  window.addEventListener('storage', sync)
  return () => window.removeEventListener('storage', sync)
}

export function setTypography(patch: Partial<TypographyPreferences>) {
  const value = parseTypography(JSON.stringify({ ...current, ...patch }))
  apply(value)
  try {
    localStorage.setItem(TYPOGRAPHY_STORAGE_KEY, JSON.stringify(value))
  } catch {
    // The current session still works when device storage is unavailable.
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useTypography() {
  return useSyncExternalStore(subscribe, () => current, () => defaults)
}
