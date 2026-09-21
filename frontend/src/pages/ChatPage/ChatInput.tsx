import {
  ArrowUp02Icon,
  Cancel01Icon,
  Mic01Icon,
  PlusSignIcon,
  SchoolTieIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ChatAttachmentIcon, CsvPreviewButton, useWorkspaceUploads } from './ChatCsvPreview'
import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

import type {
  ChatFileAttachment,
  ChatImageAttachment,
  ChatQueueingPreference,
  ChatTurnQueueSnapshot,
  ChatTurnSendPayload,
} from '@/components/chat/chatTurnQueue'
import type { FinancialMission } from '@/features/missions'
import { recordInputToNextPaint } from '@/lib/performanceMetrics'
import { cn } from '@/lib/utils'
import {
  discardChatAttachment,
  discardChatAttachments,
  uploadChatAttachment,
} from '@/shared/api/chatAttachments'
import { AgentActivityPill, type AgentActivityState } from './AgentActivityPill'
import { ChatInputQueue } from './ChatInputQueue'
import { ChatModelEffortPicker } from './ChatModelEffortPicker'
import { ContextWindowIndicator } from './ContextWindowIndicator'
import { FinancialMissionPlanChip } from './FinancialMissionPlanChip'
import { ImagePreviewDialog } from './ImagePreviewDialog'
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
const CHAT_IMAGE_MEDIA_TYPES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp'])

const readImageFile = (file: File): Promise<string> =>
  new Promise((resolve, reject) => {
    if (!CHAT_IMAGE_MEDIA_TYPES.has(file.type)) {
      reject(new Error(`${file.name} is not a supported image`))
      return
    }
    if (file.size <= 0 || file.size > MAX_CHAT_IMAGE_BYTES) {
      reject(new Error(`${file.name} must be smaller than 20 MB`))
      return
    }
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error ?? new Error(`Could not read ${file.name}`))
    reader.onload = () => resolve(String(reader.result))
    reader.readAsDataURL(file)
  })

type StagedChatAttachment =
  | { kind: 'image'; attachment: ChatImageAttachment }
  | { kind: 'file'; attachment: ChatFileAttachment }

async function stageChatAttachment(sessionId: string, file: File): Promise<StagedChatAttachment> {
  if (!CHAT_IMAGE_MEDIA_TYPES.has(file.type)) {
    return {
      kind: 'file',
      attachment: await uploadChatAttachment(sessionId, file),
    }
  }

  const upload = uploadChatAttachment(sessionId, file)
  try {
    const [previewUrl, uploaded] = await Promise.all([readImageFile(file), upload])
    return {
      kind: 'image',
      attachment: { ...uploaded, previewUrl, detail: 'high' },
    }
  } catch (error) {
    const uploaded = await upload.catch(() => null)
    if (uploaded) await discardChatAttachment(sessionId, uploaded.id)
    throw error
  }
}

async function resolveStagedChatAttachments(
  sessionId: string,
  results: PromiseSettledResult<StagedChatAttachment>[],
  isActiveSession: boolean
): Promise<StagedChatAttachment[]> {
  const successful = results.flatMap((result) =>
    result.status === 'fulfilled' ? [result.value] : []
  )
  const failure = results.find(
    (result): result is PromiseRejectedResult => result.status === 'rejected'
  )
  if (failure || !isActiveSession) {
    await discardChatAttachments(
      sessionId,
      successful.map((result) => result.attachment)
    )
  }
  if (failure) throw failure.reason
  return isActiveSession ? successful : []
}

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
  sessionId?: string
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
  sessionId,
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
  agentActivityState = null,
  financialMission = null,
  contextWindowUsage = null,
  missionArmed = false,
  onMissionArmedChange,
}: ChatInputProps) {
  const [input, setComposerInput] = useState(externalInput)
  const [mentions, setComposerMentions] = useState(externalMentions)
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [previewImageId, setPreviewImageId] = useState<string | null>(null)
  const [isDragActive, setIsDragActive] = useState(false)
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  const [pendingUploads, setPendingUploads] = useState(0)
  const isUploading = pendingUploads > 0
  const [mentionMenuOpenKey, setMentionMenuOpenKey] = useState(0)
  const [mentionMenuOpen, setMentionMenuOpen] = useState(false)
  const activeAttachmentSessionRef = useRef<string | undefined>(sessionId)
  const payloadRef = useRef<ChatTurnSendPayload>({
    query: externalInput,
    mentions: externalMentions,
    images: [],
  })

  useEffect(() => {
    activeAttachmentSessionRef.current = sessionId
    return () => {
      activeAttachmentSessionRef.current = undefined
      if (!sessionId) return
      const staged = [...(payloadRef.current.images ?? []), ...(payloadRef.current.files ?? [])]
      payloadRef.current = { ...payloadRef.current, images: [], files: [] }
      if (staged.length > 0) {
        void discardChatAttachments(sessionId, staged).catch(() => undefined)
      }
    }
  }, [sessionId])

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
    if (isUploading) return
    const payload = payloadRef.current
    const q = String(payload.query ?? '')
    if (q.trim() || (payload.images?.length ?? 0) > 0 || (payload.files?.length ?? 0) > 0) {
      payloadRef.current = { query: '', mentions: EMPTY_MENTIONS, images: [] }
      setComposerInput('')
      setComposerMentions(EMPTY_MENTIONS)
      setPreviewImageId(null)
      setImages([])
      setFiles([])
      setInput('')
      setMentions(EMPTY_MENTIONS)
      handleSend(payload)
    }
  }, [handleSend, isUploading, setInput, setMentions])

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
      if (next.length === 0) return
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

  const addFiles = useCallback((next: ChatFileAttachment[]) => {
    setFiles((current) => {
      const merged = [...current, ...next]
      payloadRef.current = { ...payloadRef.current, files: merged }
      return merged
    })
  }, [])

  const stageFiles = useCallback((selectedFiles: File[]) => {
    if (isUploading) return
      let remainingImages = Math.max(0, MAX_CHAT_IMAGES - images.length)
      let droppedImages = 0
      const files = selectedFiles.filter((file) => {
        if (!CHAT_IMAGE_MEDIA_TYPES.has(file.type)) return true
        if (remainingImages > 0) {
          remainingImages -= 1
          return true
        }
        droppedImages += 1
        return false
      })
      if (droppedImages > 0) {
        toast.error(`You can attach up to ${MAX_CHAT_IMAGES} images`)
      }
      if (!sessionId) {
        toast.error('Open a Chat before attaching files')
        return
      }
      setPendingUploads((current) => current + 1)
      void Promise.allSettled(files.map((file) => stageChatAttachment(sessionId, file)))
        .then(async (results) => {
          const successful = await resolveStagedChatAttachments(
            sessionId,
            results,
            activeAttachmentSessionRef.current === sessionId
          )
          const selectedImages = successful.flatMap((result) =>
            result.kind === 'image' ? [result.attachment] : []
          )
          const uploadedFiles = successful.flatMap((result) =>
            result.kind === 'file' ? [result.attachment] : []
          )
          if (selectedImages.length > 0) addImages(selectedImages)
          if (uploadedFiles.length > 0) addFiles(uploadedFiles)
        })
        .catch((error: unknown) =>
          toast.error('Could not add files', {
            description: error instanceof Error ? error.message : undefined,
          })
        )
        .finally(() => setPendingUploads((current) => Math.max(0, current - 1)))
  }, [addFiles, addImages, images.length, isUploading, sessionId])

  useWorkspaceUploads(files, images, stageFiles, isUploading)

  useEffect(() => {
    const isFileDrag = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types ?? []).includes('Files') ||
      Array.from(event.dataTransfer?.items ?? []).some((item) => item.kind === 'file')

    const handleDragOver = (event: DragEvent) => {
      if (!isFileDrag(event) || !event.dataTransfer) return
      event.preventDefault()
      event.stopPropagation()
      event.dataTransfer.dropEffect = 'copy'
      setIsDragActive(true)
    }

    const handleDrop = (event: DragEvent) => {
      setIsDragActive(false)
      if (!isFileDrag(event) || !event.dataTransfer) return
      event.preventDefault()
      event.stopPropagation()
      const items = Array.from(event.dataTransfer.items ?? []).filter(
        (item) => item.kind === 'file'
      )
      const files = Array.from(event.dataTransfer.files ?? [])
      const dropped = files.length
        ? files
        : items.flatMap((item) => {
            const file = item.getAsFile()
            return file ? [file] : []
          })
      const accepted = dropped.filter(
        (_file, index) => !items[index]?.webkitGetAsEntry?.()?.isDirectory
      )
      if (accepted.length !== dropped.length)
        toast.error('Folders cannot be attached. Choose files instead.')
      stageFiles(accepted)
    }

    const reset = () => setIsDragActive(false)
    const handleDragLeave = (event: DragEvent) => {
      // Moving between composer, transcript and sidebar is still inside the window.
      if (
        event.relatedTarget instanceof Node &&
        document.documentElement.contains(event.relatedTarget)
      )
        return
      reset()
    }
    window.addEventListener('dragenter', handleDragOver, true)
    window.addEventListener('dragover', handleDragOver, true)
    window.addEventListener('dragleave', handleDragLeave, true)
    window.addEventListener('drop', handleDrop, true)
    window.addEventListener('dragend', reset)
    window.addEventListener('blur', reset)
    return () => {
      window.removeEventListener('dragenter', handleDragOver, true)
      window.removeEventListener('dragover', handleDragOver, true)
      window.removeEventListener('dragleave', handleDragLeave, true)
      window.removeEventListener('drop', handleDrop, true)
      window.removeEventListener('dragend', reset)
      window.removeEventListener('blur', reset)
    }
  }, [stageFiles])

  const handleAddFiles = useCallback(() => {
    if (isUploading) return
    const picker = document.createElement('input')
    picker.type = 'file'
    picker.multiple = true
    picker.onchange = () => stageFiles(Array.from(picker.files ?? []))
    picker.click()
  }, [isUploading, stageFiles])

  const removeImage = useCallback(
    async (id: string) => {
      const attachment = payloadRef.current.images?.find((image) => image.id === id)
      if (!attachment || !sessionId) return
      try {
        await discardChatAttachment(sessionId, id)
      } catch (error) {
        toast.error('Could not remove file', {
          description: error instanceof Error ? error.message : undefined,
        })
        return
      }
      setImages((current) => {
        const next = current.filter((image) => image.id !== id)
        payloadRef.current = { ...payloadRef.current, images: next }
        return next
      })
    },
    [sessionId]
  )

  const removeFile = useCallback(
    async (id: string) => {
      const attachment = payloadRef.current.files?.find((file) => file.id === id)
      if (!attachment || !sessionId) return
      try {
        await discardChatAttachment(sessionId, id)
      } catch (error) {
        toast.error('Could not remove file', {
          description: error instanceof Error ? error.message : undefined,
        })
        return
      }
      setFiles((current) => {
        const next = current.filter((file) => file.id !== id)
        payloadRef.current = { ...payloadRef.current, files: next }
        return next
      })
    },
    [sessionId]
  )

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
        {turnQueue ? (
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
          data-chat-input-mode="default"
          className="vestry-chat-composer-surface relative flex flex-col rounded-[20px] border transition-[border-color,box-shadow] duration-200 ease-out"
        >
          {isDragActive ? (
            <output
              className="pointer-events-none absolute inset-0 z-40 flex items-center justify-center rounded-[inherit] bg-zinc-200/60"
              data-composer-file-drop-overlay
            >
              <span className="inline-flex items-center gap-1 rounded-md border border-zinc-200/50 bg-white px-3 py-1 text-sm text-zinc-900 shadow">
                Drop to attach
              </span>
            </output>
          ) : null}
          <div className="min-w-0">
            {(images.length > 0 || files.length > 0) ? (
              <div className="p-2 pb-1.5" data-composer-attachments data-visible-attachments>
                <div
                  className="w-full overflow-x-auto p-px [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                  data-composer-attachments-scroll-container
                  aria-label="Attached files"
                >
                  <div className="flex min-w-max items-end gap-2" data-composer-attachments-row>
                    {images.map((image) => (
                      <div
                        key={image.id}
                        className="relative inline-flex size-20 shrink-0 cursor-default overflow-visible rounded-[10px] border border-[rgba(24,24,27,0.12)] focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
                      >
                        <ImagePreviewDialog
                          src={image.previewUrl ?? image.contentHref}
                          alt={image.name}
                          filename={image.name}
                          open={previewImageId === image.id}
                          onOpenChange={(open) => setPreviewImageId(open ? image.id : null)}
                          triggerContent={
                            <button
                              type="button"
                              aria-label={`Preview ${image.name}`}
                              className="absolute inset-0 cursor-pointer overflow-hidden rounded-[10px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                            >
                              <img
                                src={image.previewUrl ?? image.contentHref}
                                alt={image.name}
                                className="size-full object-cover"
                              />
                            </button>
                          }
                        />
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
                            void removeImage(image.id)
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
                    {files.map((file) => (
                      <div
                        key={file.id}
                        className="relative flex h-20 w-56 shrink-0 items-center gap-3 rounded-[10px] border border-[rgba(24,24,27,0.12)] bg-white px-3 pr-8"
                      >
                        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-500">
                          <ChatAttachmentIcon file={file} />
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate text-[13px] font-medium text-zinc-800">
                            {file.name}
                          </span>
                          <span className="block truncate text-[11px] text-zinc-400">
                            {file.mediaType}
                          </span>
                        </span>
                        <CsvPreviewButton file={file} />
                        <button
                          type="button"
                          aria-label={`Remove ${file.name}`}
                          onPointerDown={(event) => {
                            event.preventDefault()
                            event.stopPropagation()
                          }}
                          onClick={(event) => {
                            event.preventDefault()
                            event.stopPropagation()
                            void removeFile(file.id)
                          }}
                          className="absolute right-2 top-2 flex size-4 items-center justify-center rounded-full bg-zinc-900 text-white shadow-sm"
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
                'px-2.5 pb-1',
                images.length > 0 || files.length > 0 ? 'pt-0' : 'pt-3'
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
                disabled={isUploading}
                canSend={
                  !isUploading && (input.trim().length > 0 || images.length > 0 || files.length > 0)
                }
                focusKey={focusKey}
                mentionMenuOpenKey={mentionMenuOpenKey}
                onMentionMenuOpenChange={setMentionMenuOpen}
                compact={false}
                onPayloadChange={handlePayloadChange}
                onAddFiles={handleAddFiles}
                onEnableMission={onMissionArmedChange ? handleEnableMission : undefined}
                onSend={handleComposerSend}
              />
            </div>
          </div>

          <div className="flex items-center justify-between px-1.5 pb-1.5 pt-0">
            {/* Left: Mention picker */}
            <div className="flex items-center gap-[5px]">
              <button
                type="button"
                className="group flex items-center justify-center size-8 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Add files or mentions"
                aria-expanded={mentionMenuOpen}
                aria-haspopup="listbox"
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
            <div className="flex items-center gap-1.5">
              {contextWindowUsage ? (
                <ContextWindowIndicator usage={contextWindowUsage} className="-mr-1.5" />
              ) : null}
              <div>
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
                  canSend={
                    !isUploading && (Boolean(input.trim()) || images.length > 0 || files.length > 0)
                  }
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
