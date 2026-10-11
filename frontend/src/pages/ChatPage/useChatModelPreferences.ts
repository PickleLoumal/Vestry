import { scopedUserStorageKey } from '@/shared/userStorage'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  CHAT_MODEL_PROVIDERS,
  DEFAULT_CHAT_MODEL_ID,
  getModelById,
  isAllowedChatModelId,
  providerForChatModel,
} from './chatModelSelection'

export interface ChatModelPreferences {
  defaultModeId: string
  enabledModelKeys: string[]
}

export const CHAT_MODEL_PREFERENCES_KEY = 'vestry_chat_model_preferences_v1'
const CHANGE_EVENT = 'vestry:chat-model-preferences-changed'

/** Persist only supported modes and always keep the default available. */
export function normalizeChatModelPreferences(value: unknown): ChatModelPreferences {
  const stored = value && typeof value === 'object' ? (value as Partial<ChatModelPreferences>) : {}
  const migrated =
    typeof stored.defaultModeId === 'string' ? getModelById(stored.defaultModeId).id : ''
  const defaultModeId = isAllowedChatModelId(migrated) ? migrated : DEFAULT_CHAT_MODEL_ID
  const defaultKey = providerForChatModel(defaultModeId).key
  const knownKeys = CHAT_MODEL_PROVIDERS.map((model) => model.key)
  const validKeys = (keys: unknown, fallback: string[]) =>
    Array.isArray(keys)
      ? [
          ...new Set(
            keys.filter((key): key is string => typeof key === 'string' && knownKeys.includes(key))
          ),
        ]
      : fallback
  const enabledModelKeys = validKeys(stored.enabledModelKeys, knownKeys)
  if (!enabledModelKeys.includes(defaultKey)) enabledModelKeys.push(defaultKey)
  return {
    defaultModeId,
    enabledModelKeys,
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

export function enabledChatModels(preferences: ChatModelPreferences) {
  return CHAT_MODEL_PROVIDERS.filter((model) => preferences.enabledModelKeys.includes(model.key))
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

  const providers = useMemo(() => enabledChatModels(preferences), [preferences])
  return { preferences, updatePreferences, providers }
}
