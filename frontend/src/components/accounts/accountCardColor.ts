import { useSyncExternalStore } from 'react'

export const ACCOUNT_CARD_COLORS = [
  { id: 'blue', label: 'Vestry blue', value: 'var(--color-primary)' },
  { id: 'graphite', label: 'Graphite', value: '#414247' },
  { id: 'pine', label: 'Deep pine', value: '#36584d' },
] as const
export type AccountCardColor = (typeof ACCOUNT_CARD_COLORS)[number]['id']
const PREFIX = 'vestry:account-card-color:'
const CHANGE_EVENT = 'vestry:account-card-color-change'
const transient = new Map<string, AccountCardColor>()

export function readAccountCardColor(accountId: string): AccountCardColor {
  const fallback = transient.get(accountId)
  if (fallback) return fallback
  try {
    const saved = window.localStorage.getItem(`${PREFIX}${accountId}`)
    return ACCOUNT_CARD_COLORS.find((color) => color.id === saved)?.id ?? 'blue'
  } catch {
    return 'blue'
  }
}

function subscribe(listener: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== null && !event.key.startsWith(PREFIX)) return
    if (event.key === null) transient.clear()
    else transient.delete(event.key.slice(PREFIX.length))
    listener()
  }
  window.addEventListener(CHANGE_EVENT, listener)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(CHANGE_EVENT, listener)
    window.removeEventListener('storage', onStorage)
  }
}

/** Local appearance preference, scoped to the ledger's globally unique account ID. */
export function useAccountCardColor(accountId: string) {
  const color = useSyncExternalStore(
    subscribe,
    () => readAccountCardColor(accountId),
    () => 'blue' as const
  )
  const selectColor = (next: AccountCardColor) => setAccountCardColor(accountId, next)
  return [color, selectColor] as const
}

export function setAccountCardColor(accountId: string, next: AccountCardColor) {
  try {
    window.localStorage.setItem(`${PREFIX}${accountId}`, next)
    transient.delete(accountId)
  } catch {
    // Storage restrictions must not disable the live appearance control.
    transient.set(accountId, next)
  }
  window.dispatchEvent(new Event(CHANGE_EVENT))
}
