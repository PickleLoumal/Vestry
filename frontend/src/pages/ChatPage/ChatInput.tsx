import {
  ArrowUp,
  ChevronDown,
  Globe2,
  Infinity as InfinityIcon,
  Paperclip,
  ReceiptText,
  Square,
} from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'

import geminiIconUrl from '@/assets/icons/gemini.svg'
import { cn } from '@/lib/utils'

// ── Brand icons ──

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

export type ModelSelection = {
  id: string
  provider: 'xai' | 'gemini'
  providerModel: string
  label: string
}

// Each provider: display name, icon, fast id, reasoning id
const PROVIDERS: {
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
    label: 'Grok 4.20',
    icon: (s) => <GrokIcon size={s} />,
    fastId: 'fast',
    fastModel: 'grok-4.20-0309-non-reasoning',
    thinkingId: 'reasoning',
    thinkingModel: 'grok-4.20-reasoning',
  },
  {
    provider: 'gemini',
    label: 'Gemini 3 Flash',
    icon: (s) => <BrandIcon src={geminiIconUrl} size={s} />,
    fastId: 'gemini',
    fastModel: 'gemini-3-flash-preview',
    thinkingId: 'gemini-thinking',
    thinkingModel: 'gemini-3-flash-preview',
  },
]

function resolveModel(id: string): ModelSelection {
  for (const p of PROVIDERS) {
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
  const fallback = PROVIDERS[0]
  return {
    id: fallback.thinkingId,
    provider: fallback.provider,
    providerModel: fallback.thinkingModel,
    label: fallback.label,
  }
}

export const getModelById = (id: string) => resolveModel(id)

function providerForId(id: string) {
  return PROVIDERS.find((p) => p.fastId === id || p.thinkingId === id) ?? PROVIDERS[0]
}

function isThinking(id: string) {
  const p = providerForId(id)
  return id === p.thinkingId
}

// ── Chat modes (Cursor-style single selector; one active at a time) ──
const STANDARD_MODE = {
  id: null as const,
  label: 'Agent',
  icon: InfinityIcon,
  prompt: null as string | null,
}

const MODES = [
  STANDARD_MODE,
  { id: 'smart-log' as const, label: 'Smart Log', icon: ReceiptText, prompt: '帮我记一笔账：' },
] as const

type ModeId = (typeof MODES)[number]['id']

interface ChatInputProps {
  input: string
  setInput: (value: string) => void
  isProcessing: boolean
  handleSend: () => void
  /** When set, shows a stop control while `isProcessing` to abort the active SSE stream. */
  onStopGeneration?: () => void
  model: string
  onModelChange: (model: string) => void
  webSearchEnabled?: boolean
  onWebSearchEnabledChange?: (enabled: boolean) => void
  dropUp?: boolean
}

export const ChatInput = ({
  input,
  setInput,
  isProcessing,
  handleSend,
  onStopGeneration,
  model,
  onModelChange,
  webSearchEnabled = false,
  onWebSearchEnabledChange,
  dropUp = false,
}: ChatInputProps) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const [showModelMenu, setShowModelMenu] = useState(false)
  const [showModeMenu, setShowModeMenu] = useState(false)
  const [activeMode, setActiveMode] = useState<ModeId>(null)
  const modelMenuRef = useRef<HTMLDivElement>(null)
  const modeMenuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      const scrollHeight = textareaRef.current.scrollHeight
      textareaRef.current.style.height = `${Math.min(scrollHeight, 200)}px`
    }
  }, [input])

  // Close menus on outside click
  useEffect(() => {
    if (!showModelMenu && !showModeMenu) return
    const handler = (e: MouseEvent) => {
      if (
        showModelMenu &&
        modelMenuRef.current &&
        !modelMenuRef.current.contains(e.target as Node)
      ) {
        setShowModelMenu(false)
      }
      if (showModeMenu && modeMenuRef.current && !modeMenuRef.current.contains(e.target as Node)) {
        setShowModeMenu(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [showModelMenu, showModeMenu])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.nativeEvent.isComposing) {
      e.preventDefault()
      if (input.trim() && !isProcessing) handleSend()
    }
  }

  const handleSendClick = () => {
    if (input.trim() && !isProcessing) handleSend()
  }

  const selectMode = (mode: ModeId) => {
    if (mode !== null && mode !== activeMode) {
      const def = MODES.find((m) => m.id === mode)
      const p = def?.prompt
      if (p && !input.includes(p)) {
        setInput(input ? `${input}\n${p}` : p)
      }
    }
    setActiveMode(mode)
    setShowModeMenu(false)
  }

  const activeModeDef = MODES.find((m) => m.id === activeMode) ?? STANDARD_MODE
  const ModeIcon = activeModeDef.icon

  const currentProvider = providerForId(model)
  const thinking = isThinking(model)

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className="w-full max-w-3xl pointer-events-auto relative">
        <div
          className={`
          relative flex flex-col p-1.5
          bg-zinc-100/80
          rounded-[10px]
          border border-zinc-200/50
          transition-all duration-200
          ${isProcessing ? 'opacity-70' : ''}
        `}
        >
          <div className="bg-white rounded-[10px] shadow-sm border border-zinc-200/50 pt-[6px] pb-[2px] pl-4 pr-2">
            <textarea
              ref={textareaRef}
              rows={1}
              className="
                w-full bg-transparent 
                text-[15px] text-zinc-900 placeholder:text-zinc-400
                resize-none outline-none 
                font-sans font-normal tracking-[-0.01em] leading-[1.5]
                max-h-[200px] py-1.5 pr-2
                disabled:opacity-50 disabled:cursor-not-allowed
              "
              placeholder="Ask anything..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              disabled={isProcessing}
              // biome-ignore lint/a11y/noAutofocus: The chat composer should be ready for immediate typing.
              autoFocus
              spellCheck={false}
            />
          </div>

          {/* Bottom row: pl-0 lines up with white card edge; Mode uses pl-4 to match textarea inset */}
          <div className="flex items-center justify-between pl-0 pr-2 pt-1.5 pb-0.5">
            {/* Left: Mode switcher (same chrome as former Skills control) & Model selector */}
            <div className="flex items-center gap-1">
              <div className="relative" ref={modeMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowModeMenu((prev) => !prev)}
                  className="group flex items-center gap-1.5 py-1.5 pl-4 pr-2 rounded-md text-zinc-600 hover:bg-zinc-200/50 transition-colors font-normal text-[13px]"
                  aria-label={`Mode: ${activeModeDef.label}`}
                  aria-haspopup="menu"
                  aria-expanded={showModeMenu}
                >
                  <ModeIcon
                    size={14}
                    strokeWidth={2}
                    className="shrink-0 text-zinc-600 opacity-50 transition-opacity group-hover:opacity-100"
                  />
                  {activeModeDef.label}
                  <ChevronDown
                    size={12}
                    strokeWidth={2}
                    className={cn(
                      'ml-0.5 shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                      showModeMenu && 'rotate-180'
                    )}
                  />
                </button>

                {showModeMenu && (
                  <div
                    className={cn(
                      'absolute left-0 w-40 min-w-0 z-50 rounded-xl bg-white p-1',
                      'shadow-[0_12px_40px_-12px_rgba(24,24,27,0.14),0_4px_14px_-6px_rgba(24,24,27,0.07)]',
                      dropUp ? 'bottom-full mb-2' : 'top-full mt-2'
                    )}
                    role="menu"
                  >
                    {MODES.map((m) => {
                      const Icon = m.icon
                      const isActive = activeMode === m.id
                      return (
                        <button
                          key={m.id ?? 'chat'}
                          type="button"
                          role="menuitemradio"
                          aria-checked={isActive}
                          onClick={() => selectMode(m.id)}
                          className={cn(
                            'group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px]',
                            'transition-[background-color,box-shadow] duration-150 ease-out',
                            isActive
                              ? 'text-zinc-900 bg-zinc-100/90'
                              : [
                                  'text-zinc-600',
                                  'hover:bg-zinc-50/95',
                                  'hover:shadow-[0_2px_8px_-2px_rgba(24,24,27,0.08),0_1px_2px_-1px_rgba(24,24,27,0.04)]',
                                ]
                          )}
                        >
                          <span
                            className={cn(
                              'text-zinc-400 transition-colors duration-150',
                              !isActive && 'group-hover:text-zinc-500'
                            )}
                          >
                            <Icon size={16} strokeWidth={2} />
                          </span>
                          {m.label}
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>

              <button
                type="button"
                aria-label={webSearchEnabled ? 'Disable web search' : 'Enable web search'}
                aria-pressed={webSearchEnabled}
                disabled={isProcessing}
                onClick={() => onWebSearchEnabledChange?.(!webSearchEnabled)}
                className={cn(
                  'group flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] font-normal transition-colors select-none',
                  webSearchEnabled
                    ? 'bg-zinc-900 text-white hover:bg-zinc-800'
                    : 'text-zinc-500 hover:bg-zinc-200/50 hover:text-zinc-800',
                  isProcessing && 'cursor-not-allowed opacity-50'
                )}
              >
                <Globe2
                  size={14}
                  strokeWidth={2}
                  className={cn(
                    'shrink-0 transition-opacity',
                    webSearchEnabled ? 'opacity-90' : 'opacity-50 group-hover:opacity-100'
                  )}
                />
                Web
              </button>

              {/* Model selector */}
              <div className="relative" ref={modelMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowModelMenu((prev) => !prev)}
                  className="
                    group flex items-center gap-1.5 px-2 py-1.5
                    rounded-md hover:bg-zinc-200/50
                    transition-colors select-none
                    text-zinc-500 font-normal text-[13px]
                  "
                  aria-label="Select model"
                >
                  <span className="text-zinc-600">
                    {currentProvider.label}
                  </span>
                  {thinking && (
                    <span className="text-[13px] font-normal text-zinc-400">Thinking</span>
                  )}
                  <ChevronDown
                    size={12}
                    strokeWidth={2}
                    className={cn(
                      'ml-0.5 shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                      showModelMenu && 'rotate-180'
                    )}
                  />
                </button>

                {showModelMenu && (
                  <div
                    className={cn(
                      'absolute left-0 w-52 min-w-0 z-50 rounded-xl bg-white p-1 pt-1.5',
                      'shadow-[0_12px_40px_-12px_rgba(24,24,27,0.14),0_4px_14px_-6px_rgba(24,24,27,0.07)]',
                      dropUp ? 'bottom-full mb-2' : 'top-full mt-2'
                    )}
                  >
                    <div className="px-2.5 pb-1 pt-0.5 text-[11px] font-normal text-zinc-400">model</div>
                    {PROVIDERS.map((p) => {
                      const isSelected = currentProvider.provider === p.provider
                      const providerThinking = isSelected && thinking
                      return (
                        <div key={p.provider}>
                          <button
                            type="button"
                            onClick={() => {
                              onModelChange(providerThinking ? p.thinkingId : p.fastId)
                              setShowModelMenu(false)
                            }}
                            className={cn(
                              'group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px]',
                              'transition-[background-color,box-shadow] duration-150 ease-out',
                              isSelected
                                ? 'text-zinc-900 bg-zinc-100/90'
                                : [
                                    'text-zinc-600',
                                    'hover:bg-zinc-50/95',
                                    'hover:shadow-[0_2px_8px_-2px_rgba(24,24,27,0.08),0_1px_2px_-1px_rgba(24,24,27,0.04)]',
                                  ]
                            )}
                          >
                            <span className="shrink-0">{p.icon(16)}</span>
                            <span className="min-w-0 flex-1 truncate">{p.label}</span>
                            {isSelected && (
                              <svg
                                width={16}
                                height={16}
                                viewBox="0 0 16 16"
                                className="text-zinc-900 shrink-0"
                                aria-hidden="true"
                                focusable="false"
                              >
                                <path
                                  d="M3.5 8.5l3 3 6-6.5"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="1.5"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                />
                              </svg>
                            )}
                          </button>
                          {isSelected && (
                            <div className="flex items-center justify-between px-3 py-2 ml-7">
                              <span className="text-[12px] text-zinc-400">Thinking</span>
                              <button
                                type="button"
                                role="switch"
                                aria-checked={providerThinking}
                                onClick={(e) => {
                                  e.stopPropagation()
                                  onModelChange(providerThinking ? p.fastId : p.thinkingId)
                                }}
                                className={`
                                  relative w-9 h-5 rounded-full transition-colors duration-150
                                  ${providerThinking ? 'bg-zinc-600' : 'bg-zinc-200'}
                                `}
                              >
                                <span
                                  className={`
                                    absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white
                                    shadow-sm transition-transform duration-150
                                    ${providerThinking ? 'translate-x-4' : 'translate-x-0'}
                                  `}
                                />
                              </button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            </div>

            {/* Right: mic + send */}
            <div className="flex items-center gap-1.5">
              {/* Add files / Paperclip */}
              <button
                type="button"
                className="group flex items-center justify-center size-7 rounded-full text-zinc-600 hover:text-zinc-800 hover:bg-zinc-200/50 transition-colors"
                aria-label="Add files"
              >
                <Paperclip
                  size={14}
                  strokeWidth={2}
                  className="opacity-50 transition-opacity group-hover:opacity-100"
                />
              </button>

              {/* Send or stop generation */}
              {isProcessing && onStopGeneration ? (
                <button
                  type="button"
                  onClick={() => onStopGeneration()}
                  className="group flex items-center justify-center size-7 rounded-full border transition-colors duration-150 ml-1 border-zinc-300 bg-white text-zinc-900 hover:bg-zinc-50"
                  aria-label="Stop generation"
                >
                  <Square size={12} strokeWidth={2.5} className="opacity-80 group-hover:opacity-100" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSendClick}
                  disabled={!input.trim() || isProcessing}
                  className={cn(
                    'group flex items-center justify-center size-7 rounded-full border transition-colors duration-150 ml-1',
                    input.trim() && !isProcessing
                      ? 'border-zinc-300 bg-white text-zinc-900 hover:bg-zinc-50'
                      : 'border-zinc-200/50 bg-white/50 text-zinc-400 cursor-not-allowed'
                  )}
                  aria-label="Send message"
                >
                  <ArrowUp
                    size={14}
                    strokeWidth={2}
                    className={cn(
                      'transition-opacity',
                      input.trim() && !isProcessing
                        ? 'opacity-50 group-hover:opacity-100'
                        : 'opacity-50'
                    )}
                  />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
