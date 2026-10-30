import { scopedUserStorageKey } from '@/shared/userStorage'
import { useCallback, useEffect, useRef, useState } from 'react'
import { DEFAULT_CHAT_MODEL_ID, getModelById, isAllowedChatModelId } from './chatModelSelection'

export interface ChatModelPreferences {
  defaultModeId: string
}

export const CHAT_MODEL_PREFERENCES_KEY = 'vestry_chat_model_preferences_v1'
const CHANGE_EVENT = 'vestry:chat-model-preferences-changed'

/** Persist the default mode only; catalog visibility is not a user preference. */
export function normalizeChatModelPreferences(value: unknown): ChatModelPreferences {
  const stored = value && typeof value === 'object' ? (value as Partial<ChatModelPreferences>) : {}
  const migrated =
    typeof stored.defaultModeId === 'string' ? getModelById(stored.defaultModeId).id : ''
  const defaultModeId = isAllowedChatModelId(migrated) ? migrated : DEFAULT_CHAT_MODEL_ID
  return {
    defaultModeId,
  }
}

function readPreferences(key: string | null): ChatModelPreferences {
  try {
    return normalizeChatModelPreferences(
      key ? JSON.parse(window.localStorage.getItem(key) ?? 'null') : null
    )
  } catch {
    return normalizeChatModelPreferences(null)
  }
}

/** Shared by settings and both composers; preferences never cross account boundaries. */
export function useChatModelPreferences(userId?: string | null) {
  const key = userId ? scopedUserStorageKey(CHAT_MODEL_PREFERENCES_KEY, userId) : null
  const [snapshot, setSnapshot] = useState(() => ({ key, preferences: readPreferences(key) }))
  const preferences = snapshot.key === key ? snapshot.preferences : readPreferences(key)
  const latest = useRef({ key, preferences })
  latest.current = { key, preferences }

  useEffect(() => {
    const sync = (next: ChatModelPreferences) => {
      latest.current = { key, preferences: next }
      setSnapshot(latest.current)
    }
    sync(readPreferences(key))
    const onChange = (event: Event) => {
      const change = event as CustomEvent<{ key: string; preferences: ChatModelPreferences }>
      if (key && change.detail.key === key)
        sync(normalizeChatModelPreferences(change.detail.preferences))
    }
    const onStorage = (event: StorageEvent) => {
      if (key && (event.key === key || event.key === null)) sync(readPreferences(key))
    }
    window.addEventListener(CHANGE_EVENT, onChange)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(CHANGE_EVENT, onChange)
      window.removeEventListener('storage', onStorage)
    }
  }, [key])

  const updatePreferences = useCallback(
    (
      patch:
        | Partial<ChatModelPreferences>
        | ((current: ChatModelPreferences) => Partial<ChatModelPreferences>)
    ) => {
      if (!key) return
      const base = latest.current.key === key ? latest.current.preferences : readPreferences(key)
      const next = normalizeChatModelPreferences({
        ...base,
        ...(typeof patch === 'function' ? patch(base) : patch),
      })
      // A failed write is reported by the settings surface, never presented as saved.
      window.localStorage.setItem(key, JSON.stringify(next))
      latest.current = { key, preferences: next }
      setSnapshot(latest.current)
      window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: latest.current }))
    },
    [key]
  )

  return { preferences, updatePreferences }
}
