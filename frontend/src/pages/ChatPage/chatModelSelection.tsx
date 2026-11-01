import type { ReactNode } from 'react'
import type { ChatGPTModel } from '@/shared/api/generated/model'
import { LEGACY_DEEPSEEK_MODEL_PREFERENCES } from './chatModelPreferenceMigration'

import deepseekIconUrl from '@/assets/icons/deepseek.svg'
import openaiIconUrl from '@/assets/icons/openai.svg'

const BrandIcon = ({ src, size = 16 }: { src: string; size?: number }) => (
  <img
    src={src}
    alt=""
    width={size}
    height={size}
    className="shrink-0 object-contain pointer-events-none"
    decoding="async"
  />
)

export const CHAT_REASONING_EFFORTS = ['default', 'off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'] as const
export type ChatReasoningEffort = (typeof CHAT_REASONING_EFFORTS)[number]

export type ModelSelection = {
  id: string
  provider: 'xai' | 'gemini' | 'glm' | 'deepseek' | 'qwen' | 'openai' | 'chatgpt'
  providerModel: string
  label: string
}

export type ChatModelProvider = {
  /** Stable UI / storage key (unique even when provider is the same). */
  key: string
  provider: ModelSelection['provider']
  label: string
  icon: (size?: number) => ReactNode
  providerModel: string
  contextWindow: number | null
  maxOutputTokens: number | null
  supportsVision: boolean
  /** Canonical runtime profile id for each product-visible effort. */
  effortModeIds: Partial<Record<ChatReasoningEffort, string>>
}

/** Models available to Chat, Automations, and side tasks. */
export const CHAT_MODEL_PROVIDERS: ChatModelProvider[] = [
  {
    key: 'deepseek-flash',
    provider: 'deepseek',
    label: 'DeepSeek V4.1 Flash',
    icon: (s) => <BrandIcon src={deepseekIconUrl} size={s} />,
    providerModel: 'deepseek-flash',
    // Official /models snapshot verified 2026-10-11; rendering never fetches metadata.
    contextWindow: 1_048_576,
    maxOutputTokens: 393_216,
    supportsVision: true,
    effortModeIds: {
      off: 'deepseek-flash-effort-none',
      low: 'deepseek-flash-effort-low',
      high: 'deepseek-flash-effort-high',
      max: 'deepseek-flash-effort-max',
    },
  },
  {
    key: 'deepseek-v4-pro',
    provider: 'deepseek',
    label: 'DeepSeek V4 Pro',
    icon: (s) => <BrandIcon src={deepseekIconUrl} size={s} />,
    providerModel: 'deepseek-v4-pro',
    contextWindow: 1_048_576,
    maxOutputTokens: 393_216,
    supportsVision: false,
    effortModeIds: {
      off: 'deepseek-v4-pro-effort-none',
      low: 'deepseek-v4-pro-effort-low',
      high: 'deepseek-v4-pro-effort-high',
      max: 'deepseek-v4-pro-effort-max',
    },
  },
  ...(['openai', 'chatgpt'] as const).flatMap((provider) =>
    [
      { id: 'gpt-6.1-sol', label: 'GPT-6.1 Sol', allowsOff: false },
      { id: 'gpt-6.1-terra', label: 'GPT-6.1 Terra', allowsOff: true },
      { id: 'gpt-6-astra', label: 'GPT-6 Astra', allowsOff: false },
      { id: 'gpt-6-sol', label: 'GPT-6 Sol', allowsOff: true },
      { id: 'gpt-6-luna', label: 'GPT-6 Luna', allowsOff: true },
    ].filter((model) => provider === 'chatgpt' || ['gpt-6.1-sol', 'gpt-6.1-terra'].includes(model.id))
    .map((model): ChatModelProvider => ({
      key: `${provider}:${model.id}`,
      provider,
      label: model.label,
      icon: (size) => <BrandIcon src={openaiIconUrl} size={size} />,
      providerModel: model.id,
      contextWindow: 1_050_000,
      maxOutputTokens: 128_000,
      supportsVision: true,
      effortModeIds: Object.fromEntries(
        CHAT_REASONING_EFFORTS.filter((effort) => !['default', 'minimal', 'ultra'].includes(effort) && (effort !== 'off' || model.allowsOff))
          .map((effort) => [effort, `${provider}:${model.id}:effort:${effort === 'off' ? 'none' : effort}`])
      ),
    }))
  ),
]

function chatGPTModelProvider(model: ChatGPTModel): ChatModelProvider {
  const known = CHAT_MODEL_PROVIDERS.find((item) => item.key === `chatgpt:${model.id}`)
  const efforts = model.efforts ?? (known
    ? effortOptionsForProvider(known).map((effort) => effort === 'off' ? 'none' : effort)
    : [])
  const supported = efforts
    .map((effort) => effort === 'none' ? 'off' : effort)
    .filter((effort): effort is ChatReasoningEffort =>
      CHAT_REASONING_EFFORTS.includes(effort as ChatReasoningEffort))
  return {
    key: `chatgpt:${model.id}`,
    provider: 'chatgpt',
    providerModel: model.id,
    label: model.label ?? known?.label ?? model.id,
    icon: (size) => <BrandIcon src={openaiIconUrl} size={size} />,
    contextWindow: model.context_window ?? known?.contextWindow ?? null,
    maxOutputTokens: model.max_output_tokens ?? known?.maxOutputTokens ?? null,
    supportsVision: known?.supportsVision ?? false,
    effortModeIds: Object.fromEntries((supported.length ? supported : ['default']).map(
      (effort) => [effort, `chatgpt:${model.id}:effort:${effort === 'off' ? 'none' : effort}`]
    )),
  }
}

/** Account discovery supplies subscription choices independently of the API list. */
export function withChatGPTModels(
  catalog: ChatModelProvider[],
  models: ChatGPTModel[] | undefined
): ChatModelProvider[] {
  if (!models || !catalog.some((item) => item.provider === 'chatgpt')) return catalog
  return [
    ...catalog.filter((item) => item.provider !== 'chatgpt'),
    ...models.map(chatGPTModelProvider),
  ]
}

function subscriptionSelection(
  id: string
): { provider: ChatModelProvider; effort: ChatReasoningEffort } | null {
  const match = /^chatgpt:([^\s:]{1,200}):effort:(default|none|minimal|low|medium|high|xhigh|max|ultra)$/.exec(id)
  if (!match) return null
  const [, model, wireEffort] = match
  const effort = (wireEffort === 'none' ? 'off' : wireEffort) as ChatReasoningEffort
  const provider = chatGPTModelProvider({
    id: model,
    label: model,
    efforts: [wireEffort],
    context_window: null,
    max_output_tokens: null,
  })
  return { provider, effort }
}

export const SETTINGS_MODEL_PROVIDERS = CHAT_MODEL_PROVIDERS
export const DEFAULT_CHAT_MODEL_ID = 'deepseek-flash-effort-high'

function providerByKey(
  key: string,
  catalog: ChatModelProvider[] = SETTINGS_MODEL_PROVIDERS
): ChatModelProvider {
  return catalog.find((provider) => provider.key === key) ?? catalog[0] ?? CHAT_MODEL_PROVIDERS[0]
}

function providerAndEffortForMode(
  id: string,
  catalog: ChatModelProvider[] = SETTINGS_MODEL_PROVIDERS
): { provider: ChatModelProvider; effort: ChatReasoningEffort | null } | null {
  for (const provider of catalog) {
    for (const effort of CHAT_REASONING_EFFORTS) {
      if (provider.effortModeIds[effort] === id) {
        return { provider, effort }
      }
    }
    if (
      Object.keys(provider.effortModeIds).length === 0 &&
      (provider.providerModel === id || provider.key === id)
    ) {
      return { provider, effort: null }
    }
  }
  return subscriptionSelection(id)
}

function selectionFor(provider: ChatModelProvider, id: string): ModelSelection {
  return {
    id,
    provider: provider.provider,
    providerModel: provider.providerModel,
    label: provider.label,
  }
}

function resolveModel(id: string): ModelSelection {
  const normalized = LEGACY_DEEPSEEK_MODEL_PREFERENCES[id] ?? id
  const resolved = providerAndEffortForMode(normalized)
  if (resolved) {
    return selectionFor(resolved.provider, normalized)
  }
  const fallback = providerByKey('deepseek-flash')
  return selectionFor(fallback, DEFAULT_CHAT_MODEL_ID)
}

export function getModelById(id: string): ModelSelection {
  return resolveModel(id)
}

export function providerForChatModel(
  id: string,
  catalog: ChatModelProvider[] = CHAT_MODEL_PROVIDERS
): ChatModelProvider {
  const resolved = providerAndEffortForMode(id, catalog)
  if (resolved) return resolved.provider
  const selection = resolveModel(id)
  return (
    catalog.find((provider) => provider.provider === selection.provider && provider.providerModel === selection.providerModel) ??
    catalog[0] ??
    CHAT_MODEL_PROVIDERS[0]
  )
}

export function chatModelIsThinking(id: string): boolean {
  const resolved = providerAndEffortForMode(LEGACY_DEEPSEEK_MODEL_PREFERENCES[id] ?? id)
  return resolved?.effort !== null && resolved?.effort !== undefined && resolved.effort !== 'off'
}

export function chatModelReasoningEffort(id: string): ChatReasoningEffort {
  return providerAndEffortForMode(LEGACY_DEEPSEEK_MODEL_PREFERENCES[id] ?? id)?.effort ?? 'off'
}

export function effortOptionsForProvider(provider: ChatModelProvider): ChatReasoningEffort[] {
  return CHAT_REASONING_EFFORTS.filter((effort) => provider.effortModeIds[effort] !== undefined)
}

export function chatModelIdForEffort(
  provider: ChatModelProvider,
  effort: ChatReasoningEffort
): string {
  return (
    provider.effortModeIds[effort] ??
    provider.effortModeIds.high ??
    provider.effortModeIds.off ??
    provider.providerModel
  )
}

export function chatReasoningEffortLabel(effort: ChatReasoningEffort): string {
  switch (effort) {
    case 'default':
      return 'Default'
    case 'minimal':
      return 'Minimal'
    case 'ultra':
      return 'Ultra'
    case 'off':
      return 'Off'
    case 'low':
      return 'Low'
    case 'medium':
      return 'Medium'
    case 'high':
      return 'High'
    case 'xhigh':
      return 'Extra high'
    case 'max':
      return 'Max'
  }
}

/** Preserve effort when switching models; clamp to what the target supports. */
export function coerceEffortForProvider(
  provider: ChatModelProvider,
  effort: ChatReasoningEffort
): ChatReasoningEffort {
  if (provider.effortModeIds[effort]) return effort
  if (effort !== 'off' && provider.effortModeIds.high) return 'high'
  if (provider.effortModeIds.off) return 'off'
  if (provider.effortModeIds.low) return 'low'
  if (provider.effortModeIds.high) return 'high'
  if (provider.effortModeIds.max) return 'max'
  return effortOptionsForProvider(provider)[0] ?? 'off'
}

export function chatModelModeIdsForProvider(provider: ChatModelProvider): string[] {
  const ids = CHAT_REASONING_EFFORTS.flatMap((effort) => {
    const id = provider.effortModeIds[effort]
    return id ? [id] : []
  })
  return ids.length > 0 ? ids : [provider.providerModel]
}

export function isAllowedChatModelId(id: string): boolean {
  return providerAndEffortForMode(id, CHAT_MODEL_PROVIDERS) !== null
}
