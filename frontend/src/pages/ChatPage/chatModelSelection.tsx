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

/** Settings / side-task models: chat ladder + fast GLM 4.7 variants. */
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

/** Full Z.AI GLM 5.2 ``reasoning_effort`` ladder (API accepts all of these). */
export const GLM_REASONING_EFFORTS = [
  'none',
  'minimal',
  'low',
  'medium',
  'high',
  'xhigh',
  'max',
] as const

export type GlmReasoningEffort = (typeof GLM_REASONING_EFFORTS)[number]

/** Effort UI value: binary Off/High, or the full 5.2 ladder. */
export type ChatReasoningEffort = 'off' | GlmReasoningEffort

const GLM_52_EFFORT_PREFIX = 'glm-5.2-effort-'
const GLM_51_OFF_ID = 'glm-5.1'
const GLM_51_THINKING_ID = 'glm-5.1-thinking'

/** Legacy aliases → canonical 5.2 effort mode ids. */
const LEGACY_TO_CANONICAL: Record<string, string> = {
  glm: `${GLM_52_EFFORT_PREFIX}none`,
  'glm-thinking': `${GLM_52_EFFORT_PREFIX}high`,
  'glm-thinking-max': `${GLM_52_EFFORT_PREFIX}max`,
  ...Object.fromEntries(
    GLM_REASONING_EFFORTS.map((effort) => [
      `glm-effort-${effort}`,
      `${GLM_52_EFFORT_PREFIX}${effort}`,
    ])
  ),
}

export const GLM_THINKING_MAX_ID = 'glm-thinking-max'

function canonicalizeModelId(id: string): string {
  return LEGACY_TO_CANONICAL[id] ?? id
}

function glm52EffortModeId(effort: GlmReasoningEffort): string {
  return `${GLM_52_EFFORT_PREFIX}${effort}`
}

function parseGlm52Effort(id: string): GlmReasoningEffort | null {
  const canonical = canonicalizeModelId(id)
  if (!canonical.startsWith(GLM_52_EFFORT_PREFIX)) return null
  const effort = canonical.slice(GLM_52_EFFORT_PREFIX.length)
  return (GLM_REASONING_EFFORTS as readonly string[]).includes(effort)
    ? (effort as GlmReasoningEffort)
    : null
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
  if (effort52 !== null) return effort52 !== 'none' && effort52 !== 'minimal'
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

export function effortOptionsForProvider(
  provider: ChatModelProvider
): ChatReasoningEffort[] {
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
    if (effort === 'off') return glm52EffortModeId('none')
    return glm52EffortModeId(effort)
  }
  if (provider.key === 'glm-5.1') {
    return effort === 'off' || effort === 'none' || effort === 'minimal'
      ? GLM_51_OFF_ID
      : GLM_51_THINKING_ID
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
    case 'none':
      return 'None'
    case 'minimal':
      return 'Minimal'
    case 'low':
      return 'Low'
    case 'medium':
      return 'Medium'
    case 'high':
      return 'High'
    case 'xhigh':
      return 'XHigh'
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
    return effort === 'off' ? 'none' : effort
  }
  // GLM-5.1: thinking on/off only.
  if (effort === 'off' || effort === 'none' || effort === 'minimal') return 'off'
  return 'high'
}

/** GLM ``provider_options`` for the wire / automation config. */
export function providerOptionsForChatModel(
  id: string
): { thinking: boolean; reasoning_effort?: GlmReasoningEffort } | undefined {
  const selected = getModelById(id)
  if (selected.provider !== 'glm') return undefined

  const provider = providerForChatModel(id, SETTINGS_MODEL_PROVIDERS)
  const effort = chatModelReasoningEffort(id)

  // Fast 4.7 variants: no thinking / effort wire options.
  if (provider.key === 'glm-4.7-flash' || provider.key === 'glm-4.7-flashx') {
    return undefined
  }

  if (!provider.supportsReasoningEffort) {
    // GLM-5.1: thinking toggle only — never send reasoning_effort.
    return { thinking: effort !== 'off' && effort !== 'none' && effort !== 'minimal' }
  }

  if (effort === 'off') return { thinking: false }
  // none / minimal skip thinking per Z.AI docs; still send the effort value.
  if (effort === 'none' || effort === 'minimal') {
    return { thinking: true, reasoning_effort: effort }
  }
  return { thinking: true, reasoning_effort: effort }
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
