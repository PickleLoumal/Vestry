import { useCallback, useSyncExternalStore } from 'react'
import { findCardArtwork } from './card-art/catalogue'

const PREFIX = 'vestry:account-card-art:'
const CHANGE_EVENT = 'vestry:account-card-art-change'
const stores = new Map<string, { value: string | null; listeners: Set<() => void> }>()

export function readAccountCardArt(accountId: string): string | null {
  try {
    const id = window.localStorage.getItem(`${PREFIX}${accountId}`)
    return findCardArtwork(id)?.id ?? null
  } catch {
    return null
  }
}

function refresh(accountId: string) {
  const store = stores.get(accountId)
  if (!store) return
  const value = readAccountCardArt(accountId)
  if (value !== store.value) {
    store.value = value
    for (const notify of store.listeners) notify()
  }
}

function onStorage(event: StorageEvent) {
  if (event.storageArea && event.storageArea !== window.localStorage) return
  if (event.key === null || event.key.startsWith('vestry:uploaded-card-art:')) {
    stores.forEach((_store, id) => refresh(id))
  } else if (event.key.startsWith(PREFIX)) {
    refresh(event.key.slice(PREFIX.length))
  }
}

function subscribe(accountId: string, listener: () => void) {
  if (stores.size === 0) window.addEventListener('storage', onStorage)
  let store = stores.get(accountId)
  if (!store) {
    // Re-read on first subscription to close the render/subscribe gap. Entries
    // live only while displayed; later mounts read current device preferences.
    store = { value: readAccountCardArt(accountId), listeners: new Set() }
    stores.set(accountId, store)
  }
  store.listeners.add(listener)
  return () => {
    store.listeners.delete(listener)
    if (store.listeners.size === 0) stores.delete(accountId)
    if (stores.size === 0) window.removeEventListener('storage', onStorage)
  }
}

/** Device-local card-face preference, scoped to the globally unique account ID. */
export function setAccountCardArt(accountId: string, id: string | null) {
  // Retired designs can still arrive from persisted onboarding drafts.
  if (id === 'vestry:mist' || id === 'vestry:letterhead') id = null
  if (id !== null && !findCardArtwork(id)) throw new Error('This card design is unavailable.')
  try {
    if (id === null) window.localStorage.removeItem(`${PREFIX}${accountId}`)
    else window.localStorage.setItem(`${PREFIX}${accountId}`, id)
  } catch {
    throw new Error('Unable to save your card design on this device. Please try again.')
  }
  refresh(accountId)
  window.dispatchEvent(new Event(CHANGE_EVENT))
}

export function useAccountCardArt(accountId: string) {
  const listen = useCallback((notify: () => void) => subscribe(accountId, notify), [accountId])
  const snapshot = useCallback(() => {
    const store = stores.get(accountId)
    return store ? store.value : readAccountCardArt(accountId)
  }, [accountId])
  return useSyncExternalStore(listen, snapshot, () => null)
}
