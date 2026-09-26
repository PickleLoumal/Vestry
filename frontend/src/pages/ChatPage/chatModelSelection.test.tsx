import { describe, expect, it } from 'vitest'

import {
  CHAT_MODEL_PROVIDERS,
  chatModelIdForEffort,
  chatModelIsThinking,
  chatModelReasoningEffort,
  effortOptionsForProvider,
  getModelById,
  isAllowedChatModelId,
  providerForChatModel,
} from './chatModelSelection'

describe('DeepSeek V4 chat model selection', () => {
  it('binds the Flash profile directly to the multimodal provider model', () => {
    const provider = CHAT_MODEL_PROVIDERS.find(
      (item) => item.key === 'deepseek-v4-flash-vision-exp'
    )
    if (!provider) throw new Error('DeepSeek V4 Flash Vision is missing from the chat catalog')

    const modeId = chatModelIdForEffort(provider, 'high')
    expect(modeId).toBe('deepseek-v4-flash-vision-exp-effort-high')
    expect(getModelById(modeId)).toEqual({
      id: modeId,
      provider: 'deepseek',
      providerModel: 'deepseek-v4-flash-vision-exp',
      label: 'DeepSeek V4 Flash Vision',
    })
  })

  it('keeps provider, model, and effort in one canonical profile id', () => {
    const provider = CHAT_MODEL_PROVIDERS.find((item) => item.key === 'deepseek-v4-pro')
    if (!provider) throw new Error('DeepSeek V4 Pro is missing from the chat catalog')

    const modeId = chatModelIdForEffort(provider, 'max')
    expect(modeId).toBe('deepseek-v4-pro-effort-max')
    expect(isAllowedChatModelId(modeId)).toBe(true)
    expect(chatModelReasoningEffort(modeId)).toBe('max')
    expect(providerForChatModel(modeId).key).toBe('deepseek-v4-pro')
    expect(getModelById(modeId)).toEqual({
      id: modeId,
      provider: 'deepseek',
      providerModel: 'deepseek-v4-pro',
      label: 'DeepSeek V4 Pro',
    })
    const lowModeId = chatModelIdForEffort(provider, 'low')
    expect(lowModeId).toBe('deepseek-v4-pro-effort-low')
    expect(chatModelReasoningEffort(lowModeId)).toBe('low')
    expect(chatModelIsThinking(lowModeId)).toBe(true)
    expect(effortOptionsForProvider(provider)).toEqual(['low', 'high', 'max'])
    expect(isAllowedChatModelId('deepseek-v4-pro-effort-none')).toBe(false)
    expect(isAllowedChatModelId('deepseek-v4-pro-effort-medium')).toBe(false)
    expect(isAllowedChatModelId('deepseek-v4-pro-effort-xhigh')).toBe(false)
  })
})

describe('canonical chat model ids', () => {
  it('rejects retired GLM aliases instead of translating them at read time', () => {
    expect(isAllowedChatModelId('glm')).toBe(false)
    expect(isAllowedChatModelId('glm-thinking')).toBe(false)
    expect(isAllowedChatModelId('glm-thinking-max')).toBe(false)
  })
})

describe('Qwen 3.6 chat model selection', () => {
  it('exposes the provider-native direct and thinking profiles', () => {
    const provider = CHAT_MODEL_PROVIDERS.find((item) => item.key === 'qwen3.6-27b')
    if (!provider) throw new Error('Qwen 3.6 27B is missing from the chat catalog')

    expect(chatModelIdForEffort(provider, 'off')).toBe('qwen3.6-27b')
    const thinkingMode = chatModelIdForEffort(provider, 'high')
    expect(thinkingMode).toBe('qwen3.6-27b-thinking')
    expect(isAllowedChatModelId(thinkingMode)).toBe(true)
    expect(chatModelReasoningEffort(thinkingMode)).toBe('high')
    expect(providerForChatModel(thinkingMode).key).toBe('qwen3.6-27b')
    expect(getModelById(thinkingMode)).toEqual({
      id: thinkingMode,
      provider: 'qwen',
      providerModel: 'Qwen3.6-27B',
      label: 'Qwen 3.6 27B',
    })
  })
})
