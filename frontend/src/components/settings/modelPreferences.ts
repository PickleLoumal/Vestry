import { customFetch } from '@/shared/api'

export type ModelSlotApi = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm' | 'deepseek' | 'qwen' | 'typesafe' | 'openai' | 'chatgpt'
  model: string
  enabled: boolean
  has_enable_flag: boolean
  title: string
  description: string
  group: string
  allowed_keys: string[]
  source: 'override' | 'settings' | 'catalog'
  mode?: string | null
}

export type ModelPreferencesResponse = { version: number; slots: ModelSlotApi[] }
export const MODEL_PREFERENCES_QUERY_KEY = ['agents', 'model-preferences'] as const

export function isModelSettingsSlot(slot: ModelSlotApi) {
  return (
    !['chat_default', 'genui', 'chat_suggestions'].includes(slot.slot) &&
    (slot.provider !== 'typesafe' || slot.has_enable_flag)
  )
}

export function fetchModelPreferences(): Promise<ModelPreferencesResponse> {
  return customFetch('/agents/model-preferences')
}
