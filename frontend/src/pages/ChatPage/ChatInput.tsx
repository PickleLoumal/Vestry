import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'framer-motion'
import { ArrowUp, Mic, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from './ChatModelEffortPicker'
import { ChatComposer, type ChatComposerPlaceholderVariant } from './mentions/ChatComposer'
import type { ChatMention } from './mentions/types'

/** Matches empty-state suggestion pill layout timing. */
const COMPOSER_LAYOUT_EASE = [0.23, 1, 0.32, 1] as const

/**
 * Smooth height for Lexical-driven composer growth (pill apply / multi-line).
 * Framer `layout` alone misses post-paint ContentEditable resizes; observe instead.
 * Always use border-box height — `contentRect` excludes padding and collapses pt/pb.
 */
function readBorderBoxHeight(node: HTMLElement, entry?: ResizeObserverEntry): number {
  const borderBox = entry?.borderBoxSize?.[0]?.blockSize
  if (typeof borderBox === 'number' && Number.isFinite(borderBox)) return borderBox
  return node.offsetHeight
}

function useComposerHeightAnimation(enabled: boolean) {
  const measureRef = useRef<HTMLDivElement>(null)
  const [height, setHeight] = useState<number | 'auto'>('auto')

  useLayoutEffect(() => {
    const node = measureRef.current
    if (!enabled || !node) {
      setHeight('auto')
      return
    }

    const apply = (next: number) => {
      setHeight((current) => (current === next ? current : next))
    }

    apply(readBorderBoxHeight(node))
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0]
      if (!entry) return
      apply(readBorderBoxHeight(node, entry))
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [enabled])

  return { measureRef, height }
}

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
  onAddFiles,
  dropUp = false,
  containerClassName,
  composerPlaceholderVariant = 'followUp',
  composerPlaceholder = null,
  focusMode = false,
}: ChatInputProps) => {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const prefersReducedMotion = useReducedMotion()
  const animateComposerHeight = !focusMode && !prefersReducedMotion
  const { measureRef, height: composerHeight } = useComposerHeightAnimation(animateComposerHeight)
  const payloadRef = useRef<{ query: string; mentions: ChatMention[] }>({
    query: input,
    mentions,
  })

  useEffect(() => {
    payloadRef.current = { query: input, mentions }
  }, [input, mentions])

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
          <motion.div
            initial={false}
            animate={animateComposerHeight ? { height: composerHeight } : undefined}
            transition={{
              height: {
                duration: prefersReducedMotion ? 0 : 0.2,
                ease: COMPOSER_LAYOUT_EASE,
              },
            }}
            // Overflow stays visible so the @ mention menu (absolute / drop-up) is not clipped.
            className={cn(focusMode && 'min-w-0 flex-1')}
          >
            <div
              ref={measureRef}
              className={focusMode ? 'min-w-0' : 'px-2.5 pb-1 pt-3'}
            >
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
          </motion.div>

          <div
            className={cn(
              'flex items-center',
              focusMode ? 'shrink-0' : 'justify-between px-1.5 pb-1.5 pt-0'
            )}
          >
            {/* Left: Plus */}
            <div className="flex items-center gap-0.5" hidden={focusMode}>
              <button
                type="button"
                className="group flex items-center justify-center size-8 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Add files"
                onClick={() => fileInputRef.current?.click()}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={16}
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
            </div>

            {/* Right: Model + Mic + Send */}
            <div className={cn('flex items-center gap-1.5', focusMode && 'ml-auto')}>
              <div hidden={focusMode}>
                <ChatModelEffortPicker
                  model={model}
                  onModelChange={onModelChange}
                  dropUp={dropUp}
                  pillSize="compact"
                />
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
