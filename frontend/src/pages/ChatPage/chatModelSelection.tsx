import type { ReactNode } from 'react'

import geminiIconUrl from '@/assets/icons/gemini.svg'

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

const GrokIcon = ({ size = 16 }: { size?: number }) => (
  <svg
    width={size}
    height={size}
    viewBox="0.36 0.5 33.33 32"
    fill="currentColor"
    xmlns="http://www.w3.org/2000/svg"
    aria-hidden="true"
    focusable="false"
  >
    <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436" />
    <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341" />
  </svg>
)

const GlmIcon = ({ size = 16 }: { size?: number }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-hidden="true"
    focusable="false"
  >
    <path
      d="M4.5 5.25h15v13.5h-15z"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinejoin="round"
    />
    <path
      d="M8.25 9.25h7.5M8.25 12h7.5M8.25 14.75h4.5"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
    />
  </svg>
)

export type ModelSelection = {
  id: string
  provider: 'xai' | 'gemini' | 'glm'
  providerModel: string
  label: string
}

export const CHAT_MODEL_PROVIDERS: {
  provider: ModelSelection['provider']
  label: string
  icon: (size?: number) => ReactNode
  fastId: string
  fastModel: string
  thinkingId: string
  thinkingModel: string
}[] = [
  {
    provider: 'xai',
    label: 'Grok 4.3',
    icon: (s) => <GrokIcon size={s} />,
    fastId: 'fast',
    fastModel: 'grok-4.3-latest',
    thinkingId: 'reasoning',
    thinkingModel: 'grok-4.3-latest',
  },
  {
    provider: 'gemini',
    label: 'Gemini 3.5 Flash',
    icon: (s) => <BrandIcon src={geminiIconUrl} size={s} />,
    fastId: 'gemini',
    fastModel: 'gemini-3.5-flash',
    thinkingId: 'gemini-thinking',
    thinkingModel: 'gemini-3.5-flash',
  },
  {
    provider: 'glm',
    label: 'GLM 5.1',
    icon: (s) => <GlmIcon size={s} />,
    fastId: 'glm',
    fastModel: 'glm-5.1',
    thinkingId: 'glm-thinking',
    thinkingModel: 'glm-5.1',
  },
]

function resolveModel(id: string): ModelSelection {
  for (const p of CHAT_MODEL_PROVIDERS) {
    if (id === p.fastId)
      return { id: p.fastId, provider: p.provider, providerModel: p.fastModel, label: p.label }
    if (id === p.thinkingId)
      return {
        id: p.thinkingId,
        provider: p.provider,
        providerModel: p.thinkingModel,
        label: p.label,
      }
  }
  const fallback = CHAT_MODEL_PROVIDERS[0]
  return {
    id: fallback.thinkingId,
    provider: fallback.provider,
    providerModel: fallback.thinkingModel,
    label: fallback.label,
  }
}

export function getModelById(id: string): ModelSelection {
  return resolveModel(id)
}

export function providerForChatModel(id: string) {
  return (
    CHAT_MODEL_PROVIDERS.find((p) => p.fastId === id || p.thinkingId === id) ??
    CHAT_MODEL_PROVIDERS[0]
  )
}

export function chatModelIsThinking(id: string) {
  const p = providerForChatModel(id)
  return id === p.thinkingId
}
