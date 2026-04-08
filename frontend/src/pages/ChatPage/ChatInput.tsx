import { ArrowUp, ChevronDown, Mic, Paperclip, Plus, ReceiptText, Wrench, X, Box } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'

import geminiIconUrl from '@/assets/icons/gemini.svg'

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

// ── Tool definitions ──
const TOOLS = [
  { id: 'smart-log', label: 'Smart Log', icon: ReceiptText, prompt: '帮我记一笔账：' },
] as const

type ToolId = (typeof TOOLS)[number]['id']

interface ChatInputProps {
  input: string
  setInput: (value: string) => void
  isProcessing: boolean
  handleSend: () => void
  model: string
  onModelChange: (model: string) => void
  dropUp?: boolean
}

export const ChatInput = ({
  input,
  setInput,
  isProcessing,
  handleSend,
  model,
  onModelChange,
  dropUp = false,
}: ChatInputProps) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const [showModelMenu, setShowModelMenu] = useState(false)
  const [showToolMenu, setShowToolMenu] = useState(false)
  const [activeTools, setActiveTools] = useState<Set<ToolId>>(new Set())
  const modelMenuRef = useRef<HTMLDivElement>(null)
  const toolMenuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      const scrollHeight = textareaRef.current.scrollHeight
      textareaRef.current.style.height = `${Math.min(scrollHeight, 200)}px`
    }
  }, [input])

  // Close menus on outside click
  useEffect(() => {
    if (!showModelMenu && !showToolMenu) return
    const handler = (e: MouseEvent) => {
      if (
        showModelMenu &&
        modelMenuRef.current &&
        !modelMenuRef.current.contains(e.target as Node)
      ) {
        setShowModelMenu(false)
      }
      if (showToolMenu && toolMenuRef.current && !toolMenuRef.current.contains(e.target as Node)) {
        setShowToolMenu(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [showModelMenu, showToolMenu])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (input.trim() && !isProcessing) handleSend()
    }
  }

  const handleSendClick = () => {
    if (input.trim() && !isProcessing) handleSend()
  }

  const toggleTool = (toolId: ToolId) => {
    setActiveTools((prev) => {
      const next = new Set(prev)
      if (next.has(toolId)) {
        next.delete(toolId)
      } else {
        next.add(toolId)
        // Prefill prompt when activating
        const tool = TOOLS.find((t) => t.id === toolId)
        if (tool && !input.includes(tool.prompt)) {
          setInput(input ? input + '\n' + tool.prompt : tool.prompt)
        }
      }
      return next
    })
    setShowToolMenu(false)
  }

  const removeTool = (toolId: ToolId) => {
    setActiveTools((prev) => {
      const next = new Set(prev)
      next.delete(toolId)
      return next
    })
  }

  const currentProvider = providerForId(model)
  const thinking = isThinking(model)

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className="w-full max-w-3xl pointer-events-auto relative">
        <div
          className={`
          relative flex flex-col p-1.5
          bg-zinc-100/80
          rounded-[20px]
          border border-zinc-200/50
          transition-all duration-200
          ${isProcessing ? 'opacity-70' : ''}
        `}
        >
          <div className="bg-white rounded-[14px] shadow-sm border border-zinc-200/50 pt-[6px] pb-[2px] pl-4 pr-2">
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
              autoFocus
              spellCheck={false}
            />
          </div>

          {/* Bottom row */}
          <div className="flex items-center justify-between px-2 pt-1.5 pb-0.5">
            {/* Left: Tools menu (Skills) & Model selector */}
            <div className="flex items-center gap-1">
              <div className="relative" ref={toolMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowToolMenu((prev) => !prev)}
                  className="flex items-center gap-1.5 px-2 py-1.5 rounded-md text-zinc-600 hover:bg-zinc-200/50 transition-colors font-normal text-[13px]"
                  aria-label="Skills"
                >
                  <Box size={16} strokeWidth={2} className="text-zinc-500" />
                  Skills
                  <ChevronDown size={14} strokeWidth={2} className="text-zinc-400 ml-0.5" />
                </button>

                {showToolMenu && (
                  <div
                    className={`absolute left-0 w-48 bg-white rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12),0_0_1px_rgba(0,0,0,0.1)] py-1.5 z-50 ${dropUp ? 'bottom-full mb-2' : 'top-full mt-2'}`}
                  >
                    <div className="px-3 py-2 text-[11px] font-normal text-zinc-400">tools</div>
                    {TOOLS.map((t) => {
                      const Icon = t.icon
                      const isActive = activeTools.has(t.id)
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => toggleTool(t.id)}
                          className={`
                            w-full flex items-center gap-2.5 px-3 py-2.5 text-left text-[13px]
                            transition-colors
                            ${
                              isActive
                                ? 'text-zinc-900 bg-zinc-50'
                                : 'text-zinc-600 hover:bg-zinc-50'
                            }
                          `}
                        >
                          <span className="text-zinc-400">
                            <Icon size={16} strokeWidth={2} />
                          </span>
                          {t.label}
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>

              {/* Active tool pills */}
              {TOOLS.filter((t) => activeTools.has(t.id)).map((t) => {
                const Icon = t.icon
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => removeTool(t.id)}
                    className="flex items-center gap-1 pl-2 pr-1.5 py-1 rounded-full bg-zinc-100 text-zinc-600 hover:bg-zinc-200 transition-colors group"
                  >
                    <span className="text-zinc-400">
                      <Icon size={14} strokeWidth={2} />
                    </span>
                    <span className="text-[12px]">{t.label}</span>
                    <X
                      size={12}
                      strokeWidth={2}
                      className="text-zinc-400 group-hover:text-zinc-600"
                    />
                  </button>
                )
              })}

              {/* Model selector */}
              <div className="relative ml-1" ref={modelMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowModelMenu((prev) => !prev)}
                  className="
                    flex items-center gap-1.5 px-2 py-1.5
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
                    size={14}
                    strokeWidth={2}
                    className={`text-zinc-400 ml-0.5 transition-transform duration-150 ${showModelMenu ? 'rotate-180' : ''}`}
                  />
                </button>

                {showModelMenu && (
                  <div
                    className={`absolute left-0 w-60 bg-white rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12),0_0_1px_rgba(0,0,0,0.1)] py-1.5 z-50 ${dropUp ? 'bottom-full mb-2' : 'top-full mt-2'}`}
                  >
                    <div className="px-3 py-2 text-[11px] font-normal text-zinc-400">model</div>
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
                            className={`
                              w-full flex items-center gap-2.5 px-3 py-2.5 text-left text-[13px]
                              transition-colors
                              ${isSelected ? 'text-zinc-900 bg-zinc-50' : 'text-zinc-600 hover:bg-zinc-50'}
                            `}
                          >
                            <span className="shrink-0">{p.icon(16)}</span>
                            <span className="flex-1">{p.label}</span>
                            {isSelected && (
                              <svg
                                width={16}
                                height={16}
                                viewBox="0 0 16 16"
                                className="text-zinc-900 shrink-0"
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
                className="flex items-center justify-center w-8 h-8 rounded-full text-zinc-500 hover:text-zinc-800 hover:bg-zinc-200/50 transition-colors"
                aria-label="Add files"
              >
                <Paperclip size={16} strokeWidth={2} />
              </button>

              {/* Send */}
              <button
                onClick={handleSendClick}
                disabled={!input.trim() || isProcessing}
                className={`
                  flex items-center justify-center
                  w-8 h-8 rounded-full border
                  transition-colors duration-150 ml-1
                  ${
                    input.trim() && !isProcessing
                      ? 'border-zinc-300 bg-white text-zinc-900 hover:bg-zinc-50'
                      : 'border-zinc-200/50 bg-white/50 text-zinc-400 cursor-not-allowed'
                  }
                `}
                aria-label="Send message"
              >
                <ArrowUp size={16} strokeWidth={2} />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
