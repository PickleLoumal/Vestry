import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowUp, ChevronDown, Mic, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { WebSearchGlobeIcon } from '@/components/icons/web-search-globe'
import { cn } from '@/lib/utils'
import {
  CHAT_MODEL_PROVIDERS,
  chatModelIsThinking,
  providerForChatModel,
} from './chatModelSelection'
import { ChatComposer, type ChatComposerPlaceholderVariant } from './mentions/ChatComposer'
import type { ChatMention } from './mentions/types'

interface ChatInputProps {
  input: string
  setInput: (value: string) => void
  mentions: ChatMention[]
  setMentions?: (mentions: ChatMention[]) => void
  isProcessing: boolean
  handleSend: (payload?: { query: string; mentions: ChatMention[] }) => void
  /** When set, shows a stop control while `isProcessing` to abort the active SSE stream. */
  onStopGeneration?: () => void
  isEditingMessage?: boolean
  onCancelEdit?: () => void
  focusKey?: number
  model: string
  onModelChange: (model: string) => void
  webSearchEnabled?: boolean
  onWebSearchEnabledChange?: (enabled: boolean) => void
  onAddFiles?: (files: FileList) => void
  dropUp?: boolean
  containerClassName?: string
  /** `welcome` — empty session (money + @). `followUp` — ongoing transcript. */
  composerPlaceholderVariant?: ChatComposerPlaceholderVariant
  composerPlaceholder?: string | null
  /** Keeps only the conversational surface for guided flows such as onboarding. */
  focusMode?: boolean
}

export const ChatInput = ({
  input,
  setInput,
  mentions = [],
  setMentions = () => {},
  isProcessing,
  handleSend,
  onStopGeneration,
  isEditingMessage = false,
  onCancelEdit,
  focusKey = 0,
  model,
  onModelChange,
  webSearchEnabled = false,
  onWebSearchEnabledChange,
  onAddFiles,
  dropUp = false,
  containerClassName,
  composerPlaceholderVariant = 'followUp',
  composerPlaceholder = null,
  focusMode = false,
}: ChatInputProps) => {
  const [showModelMenu, setShowModelMenu] = useState(false)
  const modelMenuRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const payloadRef = useRef<{ query: string; mentions: ChatMention[] }>({
    query: input,
    mentions,
  })

  useEffect(() => {
    payloadRef.current = { query: input, mentions }
  }, [input, mentions])

  // Close menus on outside click
  useEffect(() => {
    if (!showModelMenu) return
    const handler = (e: MouseEvent) => {
      if (
        showModelMenu &&
        modelMenuRef.current &&
        !modelMenuRef.current.contains(e.target as Node)
      ) {
        setShowModelMenu(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [showModelMenu])

  const handleSendClick = () => {
    const payload = payloadRef.current
    const q = String(payload.query ?? '')
    if (q.trim()) {
      handleSend(payload)
    }
  }

  const updateMentions =
    typeof setMentions === 'function' ? setMentions : (_mentions: ChatMention[]) => {}
  const handleComposerSend = () => {
    const payload = payloadRef.current
    const q = String(payload.query ?? '')
    if (q.trim()) {
      handleSend(payload)
    }
  }

  const currentProvider = providerForChatModel(model)
  const thinking = chatModelIsThinking(model)

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className={cn('pointer-events-auto relative w-full max-w-3xl', containerClassName)}>
        <div
          data-chat-input-mode={focusMode ? 'focus' : 'default'}
          className={cn(
            'relative flex border bg-white transition-[border-color,box-shadow] duration-200 ease-out',
            focusMode
              ? 'min-h-11 flex-row items-center gap-3 rounded-full border-zinc-200 py-2 pl-5 pr-2 shadow-[0_12px_35px_-24px_rgba(0,0,0,0.28)] focus-within:border-zinc-300 focus-within:shadow-[0_14px_38px_-24px_rgba(0,0,0,0.34)]'
              : 'flex-col rounded-[20px] border-zinc-200/85 shadow-[0_8px_18px_-18px_rgba(0,0,0,0.18)] focus-within:border-zinc-200/85 focus-within:shadow-[0_8px_18px_-18px_rgba(0,0,0,0.18)]'
          )}
        >
          <div className={focusMode ? 'min-w-0 flex-1' : 'px-4 pb-1 pt-3'}>
            {isEditingMessage ? (
              <div className="mb-1 flex items-center justify-between gap-3 rounded-lg bg-zinc-50 px-2.5 py-1.5 text-[12px] leading-normal text-zinc-500">
                <span>Editing previous message</span>
                <button
                  type="button"
                  className="inline-flex size-5 items-center justify-center rounded text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700"
                  aria-label="Cancel message edit"
                  onClick={onCancelEdit}
                >
                  <X className="size-3.5" strokeWidth={1.5} aria-hidden />
                </button>
              </div>
            ) : null}
            <ChatComposer
              input={input}
              mentions={mentions}
              dropUp={dropUp}
              placeholderVariant={composerPlaceholderVariant}
              placeholderText={composerPlaceholder}
              disabled={false}
              canSend={input.trim().length > 0}
              focusKey={focusKey}
              compact={focusMode}
              onPayloadChange={(payload) => {
                payloadRef.current = payload
                updateMentions(payload.mentions)
                setInput(payload.query)
              }}
              onSend={handleComposerSend}
            />
          </div>

          <div
            className={cn(
              'flex items-center',
              focusMode ? 'shrink-0' : 'justify-between px-4 pb-3 pt-0'
            )}
          >
            {/* Left: Plus + Web search */}
            <div className="flex items-center gap-0.5" hidden={focusMode}>
              <button
                type="button"
                className="group flex items-center justify-center size-8 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Add files"
                onClick={() => fileInputRef.current?.click()}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={20}
                  strokeWidth={1.5}
                  className="transition-opacity"
                  aria-hidden
                />
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,text/csv"
                aria-label="Select a CSV file"
                className="sr-only"
                onChange={(event) => {
                  if (event.target.files?.length) onAddFiles?.(event.target.files)
                  event.target.value = ''
                }}
              />
              <button
                type="button"
                aria-label={webSearchEnabled ? 'Disable web search' : 'Enable web search'}
                aria-pressed={webSearchEnabled}
                onClick={() => onWebSearchEnabledChange?.(!webSearchEnabled)}
                className={cn(
                  'group flex items-center rounded-full transition-colors select-none overflow-hidden',
                  webSearchEnabled
                    ? 'h-8 bg-emerald-50 pr-3.5 text-emerald-900 hover:bg-emerald-100'
                    : 'size-8 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-600'
                )}
              >
                <div className="flex size-8 shrink-0 items-center justify-center">
                  <WebSearchGlobeIcon
                    className={cn(
                      'shrink-0 transition-opacity',
                      webSearchEnabled ? 'opacity-100' : 'opacity-70 group-hover:opacity-100'
                    )}
                  />
                </div>
                {webSearchEnabled ? (
                  <span className="whitespace-nowrap text-[13px] font-normal tracking-[-0.01em]">
                    Search
                  </span>
                ) : null}
              </button>
            </div>

            {/* Right: Model + Mic + Send */}
            <div className={cn('flex items-center gap-1.5', focusMode && 'ml-auto')}>
              {/* Model selector */}
              <div className="relative" ref={modelMenuRef} hidden={focusMode}>
                <button
                  type="button"
                  onClick={() => setShowModelMenu((prev) => !prev)}
                  className="
                    group flex items-center gap-1.5 px-2 py-1.5
                    rounded-md hover:bg-zinc-100
                    transition-colors select-none
                    text-zinc-500 font-normal text-[14px]
                  "
                  aria-label="Select model"
                >
                  <span className="text-zinc-600">{currentProvider.label}</span>
                  {thinking && (
                    <span className="text-[14px] font-normal text-zinc-400">Thinking</span>
                  )}
                  <ChevronDown
                    size={14}
                    strokeWidth={1.5}
                    className={cn(
                      'ml-0.5 shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                      showModelMenu && 'rotate-180'
                    )}
                  />
                </button>

                {showModelMenu && (
                  <div
                    className={cn(
                      'absolute right-0 w-52 min-w-0 z-50 rounded-xl bg-white p-1 pt-1.5',
                      'shadow-[0_12px_40px_-12px_rgba(24,24,27,0.14),0_4px_14px_-6px_rgba(24,24,27,0.07)]',
                      dropUp ? 'bottom-full mb-2' : 'top-full mt-2'
                    )}
                  >
                    <div className="px-2.5 pb-1 pt-0.5 text-[11px] font-normal text-zinc-400">
                      model
                    </div>
                    {CHAT_MODEL_PROVIDERS.map((p) => {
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

              {/* Mic */}
              <button
                type="button"
                className="group flex items-center justify-center size-7 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Voice input"
                hidden={focusMode}
              >
                <Mic size={16} strokeWidth={1.5} className="transition-opacity" />
              </button>

              {/* While streaming: send only if composer has text (send aborts stream); otherwise stop */}
              <div className="ml-1 flex items-center gap-1">
                {isProcessing && onStopGeneration ? (
                  input.trim() ? (
                    <button
                      type="button"
                      onClick={handleSendClick}
                      className="group flex items-center justify-center size-7 rounded-full transition-colors duration-150 bg-zinc-900 text-white hover:bg-zinc-800"
                      aria-label="Send message (stops current reply)"
                    >
                      <ArrowUp
                        size={21}
                        strokeWidth={1.5}
                        className="opacity-90 transition-opacity group-hover:opacity-100"
                      />
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onStopGeneration()}
                      className="group flex items-center justify-center size-7 rounded-full transition-colors duration-150 bg-zinc-900 text-white hover:bg-zinc-800"
                      aria-label="Stop generation"
                    >
                      <span
                        className="block size-2.5 shrink-0 rounded-[2px] bg-white"
                        aria-hidden
                      />
                    </button>
                  )
                ) : (
                  <button
                    type="button"
                    onClick={handleSendClick}
                    disabled={!input.trim()}
                    className={cn(
                      'group flex items-center justify-center size-7 rounded-full transition-colors duration-150',
                      input.trim()
                        ? 'bg-zinc-900 text-white hover:bg-zinc-800'
                        : 'bg-zinc-400 text-white cursor-not-allowed'
                    )}
                    aria-label="Send message"
                  >
                    <ArrowUp
                      size={21}
                      strokeWidth={1.5}
                      className={cn(
                        'transition-opacity',
                        input.trim() ? 'opacity-90 group-hover:opacity-100' : 'opacity-100'
                      )}
                    />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
