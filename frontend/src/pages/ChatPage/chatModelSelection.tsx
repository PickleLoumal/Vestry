import type { ReactNode } from 'react'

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

export type ModelSelection = {
  id: string
  provider: 'xai' | 'gemini' | 'glm'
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
  /**
   * Z.AI docs: ``reasoning_effort`` is only supported by GLM-5.2 and above.
   * GLM-5.1 supports ``thinking`` on/off only.
   */
  supportsReasoningEffort: boolean
}

// Chat surfaces are GLM-only (5.2 + 5.1). Non-GLM providers remain valid on
// the backend for internal roles but are not user-selectable here.
export const CHAT_MODEL_PROVIDERS: ChatModelProvider[] = [
  {
    key: 'glm-5.2',
    provider: 'glm',
    label: 'GLM 5.2',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-5.2',
    supportsReasoningEffort: true,
  },
  {
    key: 'glm-5.1',
    provider: 'glm',
    label: 'GLM 5.1',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-5.1',
    supportsReasoningEffort: false,
  },
]

/** Settings / side-task models: chat profiles + fast GLM 4.7 variants. */
export const SETTINGS_MODEL_PROVIDERS: ChatModelProvider[] = [
  ...CHAT_MODEL_PROVIDERS,
  {
    key: 'glm-4.7-flash',
    provider: 'glm',
    label: 'GLM 4.7 Flash',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-4.7-flash',
    supportsReasoningEffort: false,
  },
  {
    key: 'glm-4.7-flashx',
    provider: 'glm',
    label: 'GLM 4.7 FlashX',
    icon: (s) => <BrandIcon src={zaiIconUrl} size={s} />,
    providerModel: 'glm-4.7-flashx',
    supportsReasoningEffort: false,
  },
]

/** Default chat model when nothing (valid) is stored. */
export const DEFAULT_CHAT_MODEL_ID = 'glm-5.2-effort-high'

/** GLM-5.2's three effective product modes. Compatibility aliases collapse here. */
export const GLM_REASONING_EFFORTS = ['off', 'high', 'max'] as const

export type ChatReasoningEffort = (typeof GLM_REASONING_EFFORTS)[number]
const GLM_52_EFFORT_PREFIX = 'glm-5.2-effort-'
const GLM_51_OFF_ID = 'glm-5.1'
const GLM_51_THINKING_ID = 'glm-5.1-thinking'

/** Legacy/API compatibility aliases → effective 5.2 product modes. */
const LEGACY_TO_CANONICAL: Record<string, string> = {
  glm: `${GLM_52_EFFORT_PREFIX}none`,
  'glm-thinking': `${GLM_52_EFFORT_PREFIX}high`,
  'glm-thinking-max': `${GLM_52_EFFORT_PREFIX}max`,
  'glm-effort-none': `${GLM_52_EFFORT_PREFIX}none`,
  'glm-effort-minimal': `${GLM_52_EFFORT_PREFIX}none`,
  'glm-effort-low': `${GLM_52_EFFORT_PREFIX}high`,
  'glm-effort-medium': `${GLM_52_EFFORT_PREFIX}high`,
  'glm-effort-high': `${GLM_52_EFFORT_PREFIX}high`,
  'glm-effort-xhigh': `${GLM_52_EFFORT_PREFIX}max`,
  'glm-effort-max': `${GLM_52_EFFORT_PREFIX}max`,
  [`${GLM_52_EFFORT_PREFIX}minimal`]: `${GLM_52_EFFORT_PREFIX}none`,
  [`${GLM_52_EFFORT_PREFIX}low`]: `${GLM_52_EFFORT_PREFIX}high`,
  [`${GLM_52_EFFORT_PREFIX}medium`]: `${GLM_52_EFFORT_PREFIX}high`,
  [`${GLM_52_EFFORT_PREFIX}xhigh`]: `${GLM_52_EFFORT_PREFIX}max`,
}

function canonicalizeModelId(id: string): string {
  return LEGACY_TO_CANONICAL[id] ?? id
}

function glm52EffortModeId(effort: ChatReasoningEffort): string {
  return `${GLM_52_EFFORT_PREFIX}${effort === 'off' ? 'none' : effort}`
}

function parseGlm52Effort(id: string): ChatReasoningEffort | null {
  const canonical = canonicalizeModelId(id)
  if (!canonical.startsWith(GLM_52_EFFORT_PREFIX)) return null
  const effort = canonical.slice(GLM_52_EFFORT_PREFIX.length)
  if (effort === 'none') return 'off'
  if (effort === 'high' || effort === 'max') return effort
  return null
}

function providerByKey(
  key: string,
  catalog: ChatModelProvider[] = SETTINGS_MODEL_PROVIDERS
): ChatModelProvider {
  return catalog.find((p) => p.key === key) ?? catalog[0] ?? CHAT_MODEL_PROVIDERS[0]
}

function resolveModel(id: string): ModelSelection {
  const canonical = canonicalizeModelId(id)

  const effort52 = parseGlm52Effort(canonical)
  if (effort52 !== null) {
    const glm = providerByKey('glm-5.2')
    return {
      id: glm52EffortModeId(effort52),
      provider: 'glm',
      providerModel: glm.providerModel,
      label: glm.label,
    }
  }

  if (canonical === GLM_51_OFF_ID || canonical === GLM_51_THINKING_ID) {
    const glm = providerByKey('glm-5.1')
    return {
      id: canonical,
      provider: 'glm',
      providerModel: glm.providerModel,
      label: glm.label,
    }
  }

  const flash = SETTINGS_MODEL_PROVIDERS.find(
    (provider) => provider.providerModel === canonical || provider.key === canonical
  )
  if (flash && (flash.key === 'glm-4.7-flash' || flash.key === 'glm-4.7-flashx')) {
    return {
      id: flash.providerModel,
      provider: 'glm',
      providerModel: flash.providerModel,
      label: flash.label,
    }
  }

  const fallback = providerByKey('glm-5.2')
  return {
    id: DEFAULT_CHAT_MODEL_ID,
    provider: 'glm',
    providerModel: fallback.providerModel,
    label: fallback.label,
  }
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
    catalog.find((p) => p.providerModel === selection.providerModel) ??
    catalog[0] ??
    CHAT_MODEL_PROVIDERS[0]
  )
}

export function chatModelIsThinking(id: string): boolean {
  const canonical = canonicalizeModelId(id)
  const effort52 = parseGlm52Effort(canonical)
  if (effort52 !== null) return effort52 !== 'off'
  return canonical === GLM_51_THINKING_ID
}

export function chatModelReasoningEffort(id: string): ChatReasoningEffort {
  const canonical = canonicalizeModelId(id)
  const effort52 = parseGlm52Effort(canonical)
  if (effort52 !== null) return effort52
  if (canonical === GLM_51_THINKING_ID) return 'high'
  if (canonical === GLM_51_OFF_ID) return 'off'
  return 'off'
}

export function effortOptionsForProvider(provider: ChatModelProvider): ChatReasoningEffort[] {
  if (provider.supportsReasoningEffort) return [...GLM_REASONING_EFFORTS]
  // Fast 4.7 variants have no thinking / effort control in the product UI.
  if (provider.key === 'glm-4.7-flash' || provider.key === 'glm-4.7-flashx') return []
  return ['off', 'high']
}

export function chatModelIdForEffort(
  provider: ChatModelProvider,
  effort: ChatReasoningEffort
): string {
  if (provider.key === 'glm-5.2') {
    return glm52EffortModeId(effort)
  }
  if (provider.key === 'glm-5.1') {
    return effort === 'off' ? GLM_51_OFF_ID : GLM_51_THINKING_ID
  }
  // GLM 4.7 Flash / FlashX: no effort ladder — mode id is the provider model.
  if (provider.key === 'glm-4.7-flash' || provider.key === 'glm-4.7-flashx') {
    return provider.providerModel
  }
  return DEFAULT_CHAT_MODEL_ID
}

export function chatReasoningEffortLabel(effort: ChatReasoningEffort): string {
  switch (effort) {
    case 'off':
      return 'Off'
    case 'high':
      return 'High'
    case 'max':
      return 'Max'
    default:
      return 'Off'
  }
}

/** Preserve effort when switching models; clamp to what the target supports. */
export function coerceEffortForProvider(
  provider: ChatModelProvider,
  effort: ChatReasoningEffort
): ChatReasoningEffort {
  if (provider.supportsReasoningEffort) {
    return effort
  }
  // GLM-5.1: thinking on/off only.
  if (effort === 'off') return 'off'
  return 'high'
}

export function chatModelModeIdsForProvider(provider: ChatModelProvider): string[] {
  if (provider.key === 'glm-5.2') {
    return GLM_REASONING_EFFORTS.map((effort) => glm52EffortModeId(effort))
  }
  if (provider.key === 'glm-5.1') {
    return [GLM_51_OFF_ID, GLM_51_THINKING_ID]
  }
  if (provider.key === 'glm-4.7-flash' || provider.key === 'glm-4.7-flashx') {
    return [provider.providerModel]
  }
  return []
}

export function isAllowedChatModelId(id: string): boolean {
  const canonical = canonicalizeModelId(id)
  if (parseGlm52Effort(canonical) !== null) return true
  if (canonical === GLM_51_OFF_ID || canonical === GLM_51_THINKING_ID) return true
  return false
}

/** Settings slots may also bind GLM 4.7 Flash / FlashX. */
export function isAllowedSettingsModelId(id: string): boolean {
  if (isAllowedChatModelId(id)) return true
  const canonical = canonicalizeModelId(id)
  return canonical === 'glm-4.7-flash' || canonical === 'glm-4.7-flashx'
}
