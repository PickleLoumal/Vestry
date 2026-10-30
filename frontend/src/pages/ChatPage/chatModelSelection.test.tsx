import { describe, expect, it } from 'vitest'
import {
  CHAT_MODEL_PROVIDERS,
  SETTINGS_MODEL_PROVIDERS,
  DEFAULT_CHAT_MODEL_ID,
  chatModelIdForEffort,
  chatModelReasoningEffort,
  effortOptionsForProvider,
  getModelById,
  isAllowedChatModelId,
  providerForChatModel,
} from './chatModelSelection'

describe('current DeepSeek model catalog', () => {
  it('offers V4.1 Flash and Pro and binds the real API model id', () => {
    expect(CHAT_MODEL_PROVIDERS.filter((provider) => provider.provider === 'deepseek')).toHaveLength(2)
    expect(SETTINGS_MODEL_PROVIDERS).toEqual(CHAT_MODEL_PROVIDERS)
    const provider = CHAT_MODEL_PROVIDERS[0]
    expect(provider.providerModel).toBe('deepseek-flash')
    expect(effortOptionsForProvider(provider)).toEqual(['off', 'low', 'high', 'max'])
    expect(DEFAULT_CHAT_MODEL_ID).toBe('deepseek-flash-effort-high')
    for (const effort of ['off', 'low', 'high', 'max'] as const) {
      const id = chatModelIdForEffort(provider, effort)
      expect(isAllowedChatModelId(id)).toBe(true)
      expect(getModelById(id)).toEqual({
        id,
        provider: 'deepseek',
        providerModel: 'deepseek-flash',
        label: 'DeepSeek V4.1 Flash',
      })
      expect(chatModelReasoningEffort(id)).toBe(effort)
    }
  })
  it.each(['deepseek-v4-flash-vision-exp'])(
    'keeps the effort when displaying a saved %s selection',
    (model) => {
      for (const effort of ['low', 'high', 'max']) {
        const oldId = `${model}-effort-${effort}`
        expect(isAllowedChatModelId(oldId)).toBe(false)
        expect(getModelById(oldId).id).toBe(`deepseek-flash-effort-${effort}`)
        expect(chatModelReasoningEffort(oldId)).toBe(effort)
      }
    }
  )
  it('rejects removed provider options', () => {
    for (const id of ['glm-5.2-effort-high', 'qwen3.6-27b-thinking', 'gemini', 'fast']) {
      expect(isAllowedChatModelId(id)).toBe(false)
      expect(getModelById(id).id).toBe(DEFAULT_CHAT_MODEL_ID)
    }
  })
})

it('round-trips every OpenAI and ChatGPT model and effort without crossing credential identities', () => {
  const providers = CHAT_MODEL_PROVIDERS.filter((item) => ['openai', 'chatgpt'].includes(item.provider))
  expect(providers).toHaveLength(10)
  for (const provider of providers) {
    for (const effort of effortOptionsForProvider(provider)) {
      const mode = chatModelIdForEffort(provider, effort)
      expect(isAllowedChatModelId(mode)).toBe(true)
      expect(providerForChatModel(mode).key).toBe(provider.key)
      expect(getModelById(mode).provider).toBe(provider.provider)
      expect(getModelById(mode).providerModel).toBe(provider.providerModel)
      expect(chatModelReasoningEffort(mode)).toBe(effort)
    }
  }
})

it('offers Off only for the GPT-6 models that support disabling reasoning', () => {
  for (const provider of ['openai', 'chatgpt']) {
    for (const model of ['gpt-6.1-terra', 'gpt-6-sol', 'gpt-6-luna']) {
      const mode = `${provider}:${model}:effort:none`
      expect(isAllowedChatModelId(mode)).toBe(true)
      expect(chatModelReasoningEffort(mode)).toBe('off')
    }
    for (const model of ['gpt-6.1-sol', 'gpt-6-astra']) {
      expect(isAllowedChatModelId(`${provider}:${model}:effort:none`)).toBe(false)
    }
  }
})

it('keeps the supported Pro model and its effort', () => {
  for (const effort of ['none', 'low', 'high', 'max']) {
    const id = `deepseek-v4-pro-effort-${effort}`
    expect(isAllowedChatModelId(id)).toBe(true)
    expect(getModelById(id)).toEqual({
      id,
      provider: 'deepseek',
      providerModel: 'deepseek-v4-pro',
      label: 'DeepSeek V4 Pro',
    })
  }
})
