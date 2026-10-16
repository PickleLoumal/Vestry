import type {
  ChatSessionDateFilter,
  ChatSessionGroupMode,
} from '@/pages/ChatPage/ChatSessionSidebar'
import { scopedUserStorageKey } from '@/shared/userStorage'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export interface SidebarPreferences {
  ledgerCollapsed: boolean
  chatsCollapsed: boolean
  groupMode: ChatSessionGroupMode
  dateFilter: ChatSessionDateFilter
  tagFilter: string
  collapsedGroups: string[]
  expandedGroups: string[]
  pinnedSessionOrder: string[]
  favoriteAccountIds: string[]
}

const DEFAULTS: SidebarPreferences = {
  ledgerCollapsed: false,
  chatsCollapsed: false,
  groupMode: 'date',
  dateFilter: 'all',
  tagFilter: 'all',
  collapsedGroups: [],
  expandedGroups: [],
  pinnedSessionOrder: [],
  favoriteAccountIds: [],
}
const CHANGE_EVENT = 'vestry:sidebar-preferences-changed'
export const SIDEBAR_PREFERENCES_STORAGE_KEY = 'vestry_sidebar_preferences_v1'

function readPreferences(key: string | null): SidebarPreferences {
  if (!key) return DEFAULTS
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return DEFAULTS
    const stored = JSON.parse(raw) as Partial<SidebarPreferences>
    return {
      ledgerCollapsed: stored.ledgerCollapsed === true,
      chatsCollapsed: stored.chatsCollapsed === true,
      groupMode:
        stored.groupMode === 'tag' || stored.groupMode === 'none' ? stored.groupMode : 'date',
      dateFilter:
        stored.dateFilter === 'today' || stored.dateFilter === '7d' || stored.dateFilter === '30d'
          ? stored.dateFilter
          : 'all',
      tagFilter: typeof stored.tagFilter === 'string' ? stored.tagFilter : 'all',
      collapsedGroups: Array.isArray(stored.collapsedGroups)
        ? stored.collapsedGroups.filter((key) => typeof key === 'string')
        : [],
      pinnedSessionOrder: Array.isArray(stored.pinnedSessionOrder)
        ? stored.pinnedSessionOrder.filter((id) => typeof id === 'string')
        : [],
      favoriteAccountIds: Array.isArray(stored.favoriteAccountIds)
        ? [
            ...new Set(
              stored.favoriteAccountIds.filter((id) => typeof id === 'string' && id.length > 0)
            ),
          ]
        : [],
      expandedGroups: Array.isArray(stored.expandedGroups)
        ? stored.expandedGroups.filter((key) => typeof key === 'string')
        : [],
    }
  } catch {
    // Preferences are optional; blocked storage must not block navigation.
    return DEFAULTS
  }
}

/** One actor-scoped preference contract for docked, floating, and history lists. */
export function useSidebarPreferences(userId?: string) {
  const key = useMemo(
    () => (userId ? scopedUserStorageKey(SIDEBAR_PREFERENCES_STORAGE_KEY, userId) : null),
    [userId]
  )
  const [snapshot, setSnapshot] = useState(() => ({ key, preferences: readPreferences(key) }))
  const preferences = snapshot.key === key ? snapshot.preferences : readPreferences(key)
  const latest = useRef({ key, preferences })
  latest.current = { key, preferences }

  useEffect(() => {
    const sync = (preferences: SidebarPreferences) => {
      latest.current = { key, preferences }
      setSnapshot({ key, preferences })
    }
    sync(readPreferences(key))
    const handleChange = (event: Event) => {
      const change = event as CustomEvent<{ key: string; preferences: SidebarPreferences }>
      if (key && change.detail.key === key) sync(change.detail.preferences)
    }
    const handleStorage = (event: StorageEvent) => {
      if (key && (event.key === key || event.key === null)) sync(readPreferences(key))
    }
    window.addEventListener(CHANGE_EVENT, handleChange)
    window.addEventListener('storage', handleStorage)
    return () => {
      window.removeEventListener(CHANGE_EVENT, handleChange)
      window.removeEventListener('storage', handleStorage)
    }
  }, [key])

  const updatePreferences = useCallback(
    (
      patch:
        | Partial<SidebarPreferences>
        | ((current: SidebarPreferences) => Partial<SidebarPreferences>)
    ) => {
      const current = latest.current
      const base = current.key === key ? current.preferences : readPreferences(key)
      const next = { ...base, ...(typeof patch === 'function' ? patch(base) : patch) }
      latest.current = { key, preferences: next }
      setSnapshot(latest.current)
      if (!key) return
      try {
        window.localStorage.setItem(key, JSON.stringify(next))
      } catch {
        /* Keep this session usable when storage is blocked. */
      }
      window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: { key, preferences: next } }))
    },
    [key]
  )

  return [preferences, updatePreferences] as const
}
