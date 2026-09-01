import {
  ArrowUp02Icon,
  Cancel01Icon,
  Mic01Icon,
  PlusSignIcon,
  SchoolTieIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

import type {
  ChatImageAttachment,
  ChatQueueingPreference,
  ChatTurnQueueSnapshot,
  ChatTurnSendPayload,
} from '@/components/chat/chatTurnQueue'
import type { FinancialMission } from '@/features/missions'
import { recordInputToNextPaint } from '@/lib/performanceMetrics'
import { cn } from '@/lib/utils'
import { AgentActivityPill, type AgentActivityState } from './AgentActivityPill'
import { ChatInputQueue } from './ChatInputQueue'
import { ChatModelEffortPicker } from './ChatModelEffortPicker'
import { ContextWindowIndicator } from './ContextWindowIndicator'
import { FinancialMissionPlanChip } from './FinancialMissionPlanChip'
import { chatModelReasoningEffort } from './chatModelSelection'
import { ChatComposer, type ChatComposerPlaceholderVariant } from './mentions/ChatComposer'
import { type ChatMention, chatMentionsEqual } from './mentions/types'
import type { ContextWindowUsage } from './types'

const EMPTY_MENTIONS: ChatMention[] = []
const NOOP_SET_MENTIONS = (_mentions: ChatMention[]) => {}
const NOOP_QUEUE_ITEM = (_clientUserMessageId: string) => {}
const NOOP_QUEUEING_PREFERENCE = (_preference: ChatQueueingPreference) => {}
const NOOP_QUEUE_ORDER = (_orderedIds: readonly string[]) => {}
const NOOP_QUEUE_RESUME = () => {}
const MAX_CHAT_IMAGES = 4
const MAX_CHAT_IMAGE_BYTES = 20 * 1024 * 1024
const VISION_MODEL_PREFIX = 'deepseek-v4-flash-vision-exp-effort-'

const readImageFile = (file: File): Promise<ChatImageAttachment> =>
  new Promise((resolve, reject) => {
    if (!['image/png', 'image/jpeg', 'image/gif', 'image/webp'].includes(file.type)) {
      reject(new Error(`${file.name} is not a supported image`))
      return
    }
    if (file.size <= 0 || file.size > MAX_CHAT_IMAGE_BYTES) {
      reject(new Error(`${file.name} must be smaller than 20 MB`))
      return
    }
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error ?? new Error(`Could not read ${file.name}`))
    reader.onload = () =>
      resolve({
        id: crypto.randomUUID(),
        name: file.name,
        url: String(reader.result),
        detail: 'high',
      })
    reader.readAsDataURL(file)
  })

interface TurnSubmitButtonProps {
  isProcessing: boolean
  canSend: boolean
  interruptPending: boolean
  queueingPreference: ChatQueueingPreference
  onSend: () => void
  onStop?: () => void
}

function TurnSubmitButton({
  isProcessing,
  canSend,
  interruptPending,
  queueingPreference,
  onSend,
  onStop,
}: TurnSubmitButtonProps) {
  if (isProcessing && onStop) {
    if (canSend) {
      return (
        <button
          type="button"
          onClick={onSend}
          className="group flex size-7 items-center justify-center rounded-full bg-zinc-900 text-white transition-colors duration-150 hover:bg-zinc-800"
          aria-label={queueingPreference === 'queue' ? 'Queue message' : 'Steer active turn'}
        >
          <HugeiconsIcon
            icon={ArrowUp02Icon}
            size={20}
            strokeWidth={1.6}
            className="opacity-90 transition-opacity group-hover:opacity-100"
          />
        </button>
      )
    }
    return (
      <button
        type="button"
        onClick={onStop}
        disabled={interruptPending}
        className="group flex size-7 items-center justify-center rounded-full bg-zinc-900 text-white transition-colors duration-150 hover:bg-zinc-800 disabled:cursor-wait"
        aria-label="Stop generation"
      >
        <span className="block size-2.5 shrink-0 rounded-[2px] bg-white" aria-hidden />
      </button>
    )
  }

  return (
    <button
      type="button"
      onClick={onSend}
      disabled={!canSend}
      className={cn(
        'group flex size-7 items-center justify-center rounded-full text-white transition-colors duration-150',
        canSend ? 'bg-zinc-900 hover:bg-zinc-800' : 'cursor-not-allowed bg-zinc-400'
      )}
      aria-label="Send message"
    >
      <HugeiconsIcon
        icon={ArrowUp02Icon}
        size={20}
        strokeWidth={1.6}
        className={cn(
          'transition-opacity',
          canSend ? 'opacity-90 group-hover:opacity-100' : 'opacity-100'
        )}
      />
    </button>
  )
}

function MissionModeIndicator({ onClear }: { onClear: () => void }) {
  return (
    <button
      type="button"
      aria-label="Clear Mission"
      title="Clear Mission"
      onClick={onClear}
      className="group flex h-7 items-center gap-1 rounded-full border border-transparent px-2 py-0 text-[14px] leading-[18px] text-zinc-900 transition-colors hover:bg-zinc-100"
    >
      <HugeiconsIcon
        icon={SchoolTieIcon}
        size={16}
        strokeWidth={1.65}
        className="shrink-0 group-hover:hidden"
        aria-hidden
      />
      <HugeiconsIcon
        icon={Cancel01Icon}
        size={16}
        strokeWidth={1.65}
        className="hidden shrink-0 group-hover:block"
        aria-hidden
      />
      <span>Mission</span>
    </button>
  )
}

function ActivityPillRow({
  agentActivityState,
  financialMission,
  isProcessing,
}: {
  agentActivityState: AgentActivityState | null
  financialMission: FinancialMission | null
  isProcessing: boolean
}) {
  return (
    // Always mounted: each pill animates its own enter/exit via AnimatePresence,
    // so unmounting this row would cut the exit animation short.
    <div className="mb-4 flex items-center justify-center gap-2 empty:hidden">
      <AgentActivityPill state={agentActivityState} />
      <FinancialMissionPlanChip mission={isProcessing ? financialMission : null} />
    </div>
  )
}

interface ChatInputProps {
  input: string
  setInput: (value: string) => void
  mentions: ChatMention[]
  setMentions?: (mentions: ChatMention[]) => void
  isProcessing: boolean
  handleSend: (payload?: ChatTurnSendPayload) => void
  /** When set, shows the exact server-owned interrupt control for the active turn. */
  onStopGeneration?: () => void
  turnQueue?: ChatTurnQueueSnapshot
  onSteerQueuedTurn?: (clientUserMessageId: string) => void
  onRetryQueuedTurn?: (clientUserMessageId: string) => void
  onDeleteQueuedTurn?: (clientUserMessageId: string) => void
  onEditQueuedTurn?: (clientUserMessageId: string) => void
  onOpenQueuedTurnInSideChat?: (clientUserMessageId: string) => void
  onResumeQueuedTurns?: () => void
  onReorderQueuedTurns?: (orderedIds: readonly string[]) => void
  onQueueingPreferenceChange?: (preference: ChatQueueingPreference) => void
  isEditingMessage?: boolean
  onCancelEdit?: () => void
  focusKey?: number
  model: string
  onModelChange: (model: string) => void
  dropUp?: boolean
  containerClassName?: string
  /** `welcome` — empty session (money + @). `followUp` — ongoing transcript. */
  composerPlaceholderVariant?: ChatComposerPlaceholderVariant
  composerPlaceholder?: string | null
  /** Keeps only the conversational surface for guided flows such as onboarding. */
  focusMode?: boolean
  /** Live agent phase rendered directly above the composer. */
  agentActivityState?: AgentActivityState | null
  /** Active Financial Mission for this chat — shown beside the activity pill. */
  financialMission?: FinancialMission | null
  /** Latest provider-observed usage for the active session context. */
  contextWindowUsage?: ContextWindowUsage | null
  /** The next send runs as a durable Financial Mission. */
  missionArmed?: boolean
  onMissionArmedChange?: (armed: boolean) => void
}

export const ChatInput = memo(function ChatInput({
  input: externalInput,
  setInput,
  mentions: externalMentions = EMPTY_MENTIONS,
  setMentions = NOOP_SET_MENTIONS,
  isProcessing,
  handleSend,
  onStopGeneration,
  turnQueue,
  onSteerQueuedTurn = NOOP_QUEUE_ITEM,
  onRetryQueuedTurn = NOOP_QUEUE_ITEM,
  onDeleteQueuedTurn = NOOP_QUEUE_ITEM,
  onEditQueuedTurn = NOOP_QUEUE_ITEM,
  onOpenQueuedTurnInSideChat = NOOP_QUEUE_ITEM,
  onResumeQueuedTurns = NOOP_QUEUE_RESUME,
  onReorderQueuedTurns = NOOP_QUEUE_ORDER,
  onQueueingPreferenceChange = NOOP_QUEUEING_PREFERENCE,
  isEditingMessage = false,
  onCancelEdit,
  focusKey = 0,
  model,
  onModelChange,
  dropUp = false,
  containerClassName,
  composerPlaceholderVariant = 'followUp',
  composerPlaceholder = null,
  focusMode = false,
  agentActivityState = null,
  financialMission = null,
  contextWindowUsage = null,
  missionArmed = false,
  onMissionArmedChange,
}: ChatInputProps) {
  const [input, setComposerInput] = useState(externalInput)
  const [mentions, setComposerMentions] = useState(externalMentions)
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [mentionMenuOpenKey, setMentionMenuOpenKey] = useState(0)
  const payloadRef = useRef<ChatTurnSendPayload>({
    query: externalInput,
    mentions: externalMentions,
    images: [],
  })

  useEffect(() => {
    const current = payloadRef.current
    if (current.query === externalInput && chatMentionsEqual(current.mentions, externalMentions)) {
      return
    }
    payloadRef.current = {
      ...payloadRef.current,
      query: externalInput,
      mentions: externalMentions,
    }
    setComposerInput(externalInput)
    setComposerMentions((currentMentions) =>
      chatMentionsEqual(currentMentions, externalMentions) ? currentMentions : externalMentions
    )
  }, [externalInput, externalMentions])

  const submitCurrentPayload = useCallback(() => {
    const payload = payloadRef.current
    const q = String(payload.query ?? '')
    if (q.trim() || (payload.images?.length ?? 0) > 0) {
      payloadRef.current = { query: '', mentions: EMPTY_MENTIONS, images: [] }
      setComposerInput('')
      setComposerMentions(EMPTY_MENTIONS)
      setImages([])
      setInput('')
      setMentions(EMPTY_MENTIONS)
      handleSend(payload)
    }
  }, [handleSend, setInput, setMentions])

  const handleSendClick = submitCurrentPayload
  const handleComposerSend = submitCurrentPayload

  const handlePayloadChange = useCallback(
    (payload: { query: string; mentions: ChatMention[] }) => {
      recordInputToNextPaint()
      payloadRef.current = { ...payloadRef.current, ...payload }
      setComposerInput(payload.query)
      setComposerMentions((currentMentions) =>
        chatMentionsEqual(currentMentions, payload.mentions) ? currentMentions : payload.mentions
      )
      setMentions(payload.mentions)
      setInput(payload.query)
    },
    [setInput, setMentions]
  )

  const addImages = useCallback(
    (next: ChatImageAttachment[]) => {
      setImages((current) => {
        const available = Math.max(0, MAX_CHAT_IMAGES - current.length)
        const accepted = next.slice(0, available)
        if (accepted.length < next.length) {
          toast.error(`You can attach up to ${MAX_CHAT_IMAGES} images`)
        }
        const merged = [...current, ...accepted]
        payloadRef.current = { ...payloadRef.current, images: merged }
        return merged
      })
      const effort = chatModelReasoningEffort(model)
      const visionEffort = effort === 'max' ? 'max' : effort === 'high' ? 'high' : 'low'
      const visionModel = `${VISION_MODEL_PREFIX}${visionEffort}`
      if (model !== visionModel) onModelChange(visionModel)
    },
    [model, onModelChange]
  )

  const handleAddFiles = useCallback(() => {
    const pickDesktopImages = window.vestryDesktop?.pickChatImages
    if (pickDesktopImages) {
      void pickDesktopImages()
        .then(addImages)
        .catch((error: unknown) =>
          toast.error('Could not add files', {
            description: error instanceof Error ? error.message : undefined,
          })
        )
      return
    }
    const picker = document.createElement('input')
    picker.type = 'file'
    picker.accept = 'image/png,image/jpeg,image/gif,image/webp'
    picker.multiple = true
    picker.onchange = () => {
      const files = Array.from(picker.files ?? [])
      void Promise.all(files.map(readImageFile))
        .then(addImages)
        .catch((error: unknown) =>
          toast.error('Could not add files', {
            description: error instanceof Error ? error.message : undefined,
          })
        )
    }
    picker.click()
  }, [addImages])

  const removeImage = useCallback((id: string) => {
    setImages((current) => {
      const next = current.filter((image) => image.id !== id)
      payloadRef.current = { ...payloadRef.current, images: next }
      return next
    })
  }, [])

  const handleEnableMission = useCallback(() => {
    onMissionArmedChange?.(true)
  }, [onMissionArmedChange])

  const handleClearMission = useCallback(() => {
    onMissionArmedChange?.(false)
  }, [onMissionArmedChange])

  return (
    <div className="pointer-events-none relative flex w-full flex-col items-center">
      <div className="pointer-events-auto absolute inset-x-0 bottom-full z-10 flex justify-center">
        <ActivityPillRow
          agentActivityState={agentActivityState}
          financialMission={financialMission}
          isProcessing={isProcessing}
        />
      </div>
      <div className={cn('pointer-events-auto relative w-full max-w-3xl', containerClassName)}>
        {!focusMode && turnQueue ? (
          <div className="relative px-[13px] empty:hidden">
            <div className="flex min-w-0 flex-col">
              <ChatInputQueue
                queue={turnQueue}
                onSteer={onSteerQueuedTurn}
                onRetry={onRetryQueuedTurn}
                onDelete={onDeleteQueuedTurn}
                onEdit={onEditQueuedTurn}
                onOpenInSideChat={onOpenQueuedTurnInSideChat}
                onResume={onResumeQueuedTurns}
                onReorder={onReorderQueuedTurns}
                onQueueingPreferenceChange={onQueueingPreferenceChange}
              />
            </div>
          </div>
        ) : null}
        <div
          data-chat-input-mode={focusMode ? 'focus' : 'default'}
          className={cn(
            'vestry-chat-composer-surface relative flex border transition-[border-color,box-shadow] duration-200 ease-out',
            focusMode
              ? 'min-h-11 flex-row items-center gap-3 rounded-full py-2 pl-5 pr-2'
              : 'flex-col rounded-[20px]'
          )}
        >
          <div className={cn(focusMode && 'min-w-0 flex-1')}>
            {images.length > 0 && !focusMode ? (
              <div className="p-2 pb-1.5" data-composer-attachments data-visible-attachments>
                <div
                  className="w-full overflow-x-auto p-px [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                  data-composer-attachments-scroll-container
                  aria-label="Attached images"
                >
                  <div className="flex min-w-max items-end gap-2" data-composer-attachments-row>
                    {images.map((image) => (
                      <div
                        key={image.id}
                        className="relative inline-flex size-20 shrink-0 cursor-default overflow-visible rounded-[10px] border border-[rgba(24,24,27,0.12)] focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
                      >
                        <span className="absolute inset-0 overflow-hidden rounded-[10px]">
                          <img
                            src={image.url}
                            alt={image.name}
                            className="size-full object-cover"
                          />
                        </span>
                        <button
                          type="button"
                          aria-label={`Remove ${image.name}`}
                          onPointerDown={(event) => {
                            event.preventDefault()
                            event.stopPropagation()
                          }}
                          onClick={(event) => {
                            event.preventDefault()
                            event.stopPropagation()
                            removeImage(image.id)
                          }}
                          className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-zinc-900 text-white shadow-sm"
                        >
                          <HugeiconsIcon
                            icon={Cancel01Icon}
                            size={10}
                            strokeWidth={1.8}
                            aria-hidden
                          />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}
            <div
              className={cn(
                focusMode ? 'min-w-0' : 'px-2.5 pb-1',
                !focusMode && (images.length > 0 ? 'pt-0' : 'pt-3')
              )}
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
                    <HugeiconsIcon icon={Cancel01Icon} size={14} strokeWidth={1.5} aria-hidden />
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
                canSend={input.trim().length > 0 || images.length > 0}
                focusKey={focusKey}
                mentionMenuOpenKey={mentionMenuOpenKey}
                compact={focusMode}
                onPayloadChange={handlePayloadChange}
                onAddFiles={handleAddFiles}
                onEnableMission={onMissionArmedChange ? handleEnableMission : undefined}
                onSend={handleComposerSend}
              />
            </div>
          </div>

          <div
            className={cn(
              'flex items-center',
              focusMode ? 'shrink-0' : 'justify-between px-1.5 pb-1.5 pt-0'
            )}
          >
            {/* Left: Mention picker */}
            <div className="flex items-center gap-[5px]" hidden={focusMode}>
              <button
                type="button"
                className="group flex items-center justify-center size-8 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Add files or mentions"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => setMentionMenuOpenKey((current) => current + 1)}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={16}
                  strokeWidth={1.5}
                  className="transition-opacity"
                  aria-hidden
                />
              </button>
              {missionArmed && onMissionArmedChange ? (
                <>
                  <div className="h-4 w-px bg-zinc-200/70" aria-hidden />
                  <MissionModeIndicator onClear={handleClearMission} />
                </>
              ) : null}
            </div>

            {/* Right: Model + Mic + Send */}
            <div className={cn('flex items-center gap-1.5', focusMode && 'ml-auto')}>
              {contextWindowUsage && !focusMode ? (
                <ContextWindowIndicator usage={contextWindowUsage} />
              ) : null}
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
                <HugeiconsIcon
                  icon={Mic01Icon}
                  size={16}
                  strokeWidth={1.5}
                  className="transition-opacity"
                />
              </button>

              {/* Active turn: non-empty input follows queue/steer policy; empty input stops. */}
              <div className="ml-1 flex items-center gap-1">
                <TurnSubmitButton
                  isProcessing={isProcessing}
                  canSend={Boolean(input.trim()) || images.length > 0}
                  interruptPending={turnQueue?.interruptPending ?? false}
                  queueingPreference={turnQueue?.queueingPreference ?? 'queue'}
                  onSend={handleSendClick}
                  onStop={onStopGeneration}
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
})
