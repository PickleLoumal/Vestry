import type { ReactNode } from 'react'

import deepseekIconUrl from '@/assets/icons/deepseek.svg'
import qwenIconUrl from '@/assets/icons/qwen.svg'
import zaiIconUrl from '@/assets/icons/zai.svg'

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

export const CHAT_REASONING_EFFORTS = ['off', 'low', 'high', 'max'] as const
export const GLM_REASONING_EFFORTS = ['off', 'high', 'max'] as const
export type ChatReasoningEffort = (typeof CHAT_REASONING_EFFORTS)[number]

export type ModelSelection = {
  id: string
  provider: 'xai' | 'gemini' | 'glm' | 'deepseek' | 'qwen'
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
  supportsReasoningEffort: boolean
  /** Canonical runtime profile id for each product-visible effort. */
  effortModeIds: Partial<Record<ChatReasoningEffort, string>>
}

const glm52ModeIds: ChatModelProvider['effortModeIds'] = {
  off: 'glm-5.2-effort-none',
  high: 'glm-5.2-effort-high',
  max: 'glm-5.2-effort-max',
}

const deepseekModeIds = (
  model: 'deepseek-v4-flash' | 'deepseek-v4-pro'
): ChatModelProvider['effortModeIds'] => ({
  low: `${model}-effort-low`,
  high: `${model}-effort-high`,
  max: `${model}-effort-max`,
})

/** Models available to Chat and Automations. */
export const CHAT_MODEL_PROVIDERS: ChatModelProvider[] = [
  {
    key: 'glm-5.2',
    provider: 'glm',
    label: 'GLM 5.2',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-5.2',
    supportsReasoningEffort: true,
    effortModeIds: glm52ModeIds,
  },
  {
    key: 'glm-5.1',
    provider: 'glm',
    label: 'GLM 5.1',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-5.1',
    supportsReasoningEffort: false,
    effortModeIds: { off: 'glm-5.1', high: 'glm-5.1-thinking' },
  },
  {
    key: 'deepseek-v4-flash',
    provider: 'deepseek',
    label: 'DeepSeek V4 Flash',
    icon: (s) => <BrandIcon src={deepseekIconUrl} size={s} />,
    providerModel: 'deepseek-v4-flash',
    supportsReasoningEffort: true,
    effortModeIds: deepseekModeIds('deepseek-v4-flash'),
  },
  {
    key: 'deepseek-v4-pro',
    provider: 'deepseek',
    label: 'DeepSeek V4 Pro',
    icon: (s) => <BrandIcon src={deepseekIconUrl} size={s} />,
    providerModel: 'deepseek-v4-pro',
    supportsReasoningEffort: true,
    effortModeIds: deepseekModeIds('deepseek-v4-pro'),
  },
  {
    key: 'qwen3.6-27b',
    provider: 'qwen',
    label: 'Qwen 3.6 27B',
    icon: (s) => <BrandIcon src={qwenIconUrl} size={s} />,
    providerModel: 'Qwen3.6-27B',
    supportsReasoningEffort: false,
    effortModeIds: {
      off: 'qwen3.6-27b',
      high: 'qwen3.6-27b-thinking',
    },
  },
]

/** Settings / side-task models: Chat profiles plus fast GLM 4.7 variants. */
export const SETTINGS_MODEL_PROVIDERS: ChatModelProvider[] = [
  ...CHAT_MODEL_PROVIDERS,
  {
    key: 'glm-4.7-flash',
    provider: 'glm',
    label: 'GLM 4.7 Flash',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-4.7-flash',
    supportsReasoningEffort: false,
    effortModeIds: {},
  },
  {
    key: 'glm-4.7-flashx',
    provider: 'glm',
    label: 'GLM 4.7 FlashX',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-4.7-flashx',
    supportsReasoningEffort: false,
    effortModeIds: {},
  },
]

export const DEFAULT_CHAT_MODEL_ID = 'glm-5.2-effort-high'

const LEGACY_TO_CANONICAL: Record<string, string> = {
  glm: 'glm-5.2-effort-none',
  'glm-thinking': 'glm-5.2-effort-high',
  'glm-thinking-max': 'glm-5.2-effort-max',
  'glm-effort-none': 'glm-5.2-effort-none',
  'glm-effort-minimal': 'glm-5.2-effort-none',
  'glm-effort-low': 'glm-5.2-effort-high',
  'glm-effort-medium': 'glm-5.2-effort-high',
  'glm-effort-high': 'glm-5.2-effort-high',
  'glm-effort-xhigh': 'glm-5.2-effort-max',
  'glm-effort-max': 'glm-5.2-effort-max',
  'glm-5.2-effort-minimal': 'glm-5.2-effort-none',
  'glm-5.2-effort-low': 'glm-5.2-effort-high',
  'glm-5.2-effort-medium': 'glm-5.2-effort-high',
  'glm-5.2-effort-xhigh': 'glm-5.2-effort-max',
  'deepseek-v4-flash-effort-medium': 'deepseek-v4-flash-effort-high',
  'deepseek-v4-flash-effort-xhigh': 'deepseek-v4-flash-effort-high',
  'deepseek-v4-flash-effort-none': 'deepseek-v4-flash-effort-low',
  'deepseek-v4-pro-effort-medium': 'deepseek-v4-pro-effort-high',
  'deepseek-v4-pro-effort-xhigh': 'deepseek-v4-pro-effort-high',
  'deepseek-v4-pro-effort-none': 'deepseek-v4-pro-effort-low',
}

function canonicalizeModelId(id: string): string {
  return LEGACY_TO_CANONICAL[id] ?? id
}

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
  const canonical = canonicalizeModelId(id)
  for (const provider of catalog) {
    for (const effort of CHAT_REASONING_EFFORTS) {
      if (provider.effortModeIds[effort] === canonical) {
        return { provider, effort }
      }
    }
    if (
      Object.keys(provider.effortModeIds).length === 0 &&
      (provider.providerModel === canonical || provider.key === canonical)
    ) {
      return { provider, effort: null }
    }
  }
  return null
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
  const canonical = canonicalizeModelId(id)
  const resolved = providerAndEffortForMode(canonical)
  if (resolved) {
    return selectionFor(resolved.provider, canonical)
  }
  const fallback = providerByKey('glm-5.2')
  return selectionFor(fallback, DEFAULT_CHAT_MODEL_ID)
}

export function getModelById(id: string): ModelSelection {
  return resolveModel(id)
}

export function providerForChatModel(
  id: string,
  catalog: ChatModelProvider[] = CHAT_MODEL_PROVIDERS
): ChatModelProvider {
  const selection = resolveModel(id)
  return (
    catalog.find((provider) => provider.providerModel === selection.providerModel) ??
    catalog[0] ??
    CHAT_MODEL_PROVIDERS[0]
  )
}

export function chatModelIsThinking(id: string): boolean {
  const resolved = providerAndEffortForMode(id)
  return resolved?.effort !== null && resolved?.effort !== undefined && resolved.effort !== 'off'
}

export function chatModelReasoningEffort(id: string): ChatReasoningEffort {
  return providerAndEffortForMode(id)?.effort ?? 'off'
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
    case 'off':
      return 'Off'
    case 'low':
      return 'Low'
    case 'high':
      return 'High'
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
  return 'off'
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

export function isAllowedSettingsModelId(id: string): boolean {
  return providerAndEffortForMode(id, SETTINGS_MODEL_PROVIDERS) !== null
}
