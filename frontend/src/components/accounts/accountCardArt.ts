import { useSyncExternalStore } from 'react'
import { findCardArtwork } from './card-art/catalogue'

const PREFIX = 'vestry:account-card-art:'
const CHANGE_EVENT = 'vestry:account-card-art-change'

export function readAccountCardArt(accountId: string): string | null {
  try {
    const id = window.localStorage.getItem(`${PREFIX}${accountId}`)
    return findCardArtwork(id)?.id ?? null
  } catch {
    return null
  }
}

function subscribe(listener: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(PREFIX)) listener()
  }
  window.addEventListener(CHANGE_EVENT, listener)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(CHANGE_EVENT, listener)
    window.removeEventListener('storage', onStorage)
  }
}

/** Same device-local, globally unique account scope as the existing color preference. */
export function setAccountCardArt(accountId: string, id: string | null) {
  if (id !== null && !findCardArtwork(id)) throw new Error('This card design is unavailable.')
  try {
    if (id === null) window.localStorage.removeItem(`${PREFIX}${accountId}`)
    else window.localStorage.setItem(`${PREFIX}${accountId}`, id)
  } catch {
    throw new Error('Unable to save your card design on this device. Please try again.')
  }
  window.dispatchEvent(new Event(CHANGE_EVENT))
}

export function useAccountCardArt(accountId: string) {
  return useSyncExternalStore(
    subscribe,
    () => readAccountCardArt(accountId),
    () => null
  )
}
