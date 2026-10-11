import { scopedUserStorageKey } from '@/shared/userStorage'
import { useCallback, useEffect, useRef, useState } from 'react'

export interface PlanUsagePreferences {
  extraUsage: boolean
  spendLimit: number | null
}

export const PLAN_USAGE_PREFERENCES_KEY = 'vestry_plan_usage_preferences_v1'
const CHANGE_EVENT = 'vestry:plan-usage-preferences-changed'
const DEFAULTS: PlanUsagePreferences = { extraUsage: false, spendLimit: null }

function readPreferences(key: string | null): PlanUsagePreferences {
  if (!key) return DEFAULTS
  try {
    const stored = JSON.parse(
      window.localStorage.getItem(key) ?? 'null'
    ) as Partial<PlanUsagePreferences> | null
    return {
      extraUsage: stored?.extraUsage === true,
      spendLimit:
        typeof stored?.spendLimit === 'number' &&
        Number.isFinite(stored.spendLimit) &&
        stored.spendLimit >= 0
          ? stored.spendLimit
          : null,
    }
  } catch {
    return DEFAULTS
  }
}

/** Device-local preview choices, isolated by account. Spend limits are stored in USD. */
export function usePlanUsagePreferences(userId?: string | null) {
  const key = userId ? scopedUserStorageKey(PLAN_USAGE_PREFERENCES_KEY, userId) : null
  const [snapshot, setSnapshot] = useState(() => ({ key, preferences: readPreferences(key) }))
  const preferences = snapshot.key === key ? snapshot.preferences : readPreferences(key)
  const latest = useRef({ key, preferences })
  latest.current = { key, preferences }

  useEffect(() => {
    const sync = () => {
      latest.current = { key, preferences: readPreferences(key) }
      setSnapshot(latest.current)
    }
    sync()
    const onChange = (event: Event) => {
      if (key && (event as CustomEvent<{ key: string }>).detail.key === key) sync()
    }
    const onStorage = (event: StorageEvent) => {
      if (key && (event.key === key || event.key === null)) sync()
    }
    window.addEventListener(CHANGE_EVENT, onChange)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(CHANGE_EVENT, onChange)
      window.removeEventListener('storage', onStorage)
    }
  }, [key])

  const updatePreferences = useCallback(
    (patch: Partial<PlanUsagePreferences>) => {
      if (!key) return
      const base = latest.current.key === key ? latest.current.preferences : readPreferences(key)
      const next = { ...base, ...patch }
      // Update the controls only after persistence succeeds; callers report write failures.
      window.localStorage.setItem(key, JSON.stringify(next))
      latest.current = { key, preferences: next }
      setSnapshot(latest.current)
      window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: { key } }))
    },
    [key]
  )

  return { preferences, updatePreferences }
}
