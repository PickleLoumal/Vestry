import { useSyncExternalStore } from 'react'

export type IconStyle = 'vestry' | 'classic'
export const ICON_STYLE_STORAGE_KEY = 'vestry_icon_style_v1'
const listeners = new Set<() => void>()
let fallback: IconStyle = 'vestry'
let sessionOnly = false
let initialized = false

function refresh() {
  initialized = true
  if (sessionOnly) return
  try {
    fallback = localStorage.getItem(ICON_STYLE_STORAGE_KEY) === 'classic' ? 'classic' : 'vestry'
  } catch {
    // Retain the last readable or session-only selection.
  }
}
function snapshot(): IconStyle {
  if (!initialized) refresh()
  return fallback
}
function onStorage(event: StorageEvent) {
  if (event.key === ICON_STYLE_STORAGE_KEY || event.key === null) {
    fallback = 'vestry'
    sessionOnly = false
    refresh()
    listeners.forEach((notify) => notify())
  }
}
function subscribe(notify: () => void) {
  if (listeners.size === 0) {
    window.addEventListener('storage', onStorage)
    refresh()
  }
  listeners.add(notify)
  return () => {
    listeners.delete(notify)
    if (listeners.size === 0) {
      window.removeEventListener('storage', onStorage)
      initialized = false
    }
  }
}
export function setIconStyle(value: IconStyle) {
  fallback = value
  initialized = true
  try {
    localStorage.setItem(ICON_STYLE_STORAGE_KEY, value)
    sessionOnly = false
  } catch {
    sessionOnly = true
  }
  listeners.forEach((notify) => notify())
}
export function useIconStyle() {
  return useSyncExternalStore(subscribe, snapshot, () => 'vestry' as const)
}
