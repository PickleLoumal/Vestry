import { toastIcons } from '@/components/ui/toast-icons'
import type { ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import { ArrowDown01Icon, ArrowUp01Icon } from '@/components/common/sharpArrowIcons'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { cn } from '@/lib/utils'
import {
  CheckmarkCircle01Icon,
  Copy01Icon,
  PencilEdit01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type ReactNode,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { ImagePreviewDialog } from './ImagePreviewDialog'
import { MessageTimestamp } from './MessageTimestamp'
import { ChatSourceAttachment } from './ChatCsvPreview'
import { copyTextToClipboard } from './clipboard'
import { ChatMentionPill } from './mentions/ChatMentionPill'
import type { ChatMessage, RunTimelineItem } from './types'
import { useChatAttachmentImageUrl } from './useChatAttachmentImageUrl'

interface TranscriptRowProps {
  msg: ChatMessage
  onEditMessage?: (messageId: number) => void
}

/** Collapsed bubble height before Show more — ~10–12 lines at chat body size. */
const MESSAGE_COLLAPSE_MAX_HEIGHT_PX = 240

const userMessageToolbarButtonClass =
  'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors disabled:cursor-not-allowed disabled:opacity-50 text-subtle hover:bg-muted hover:text-strong'

const userMessageBubbleClass =
  'vestry-user-message-bubble w-fit max-w-[77%] min-w-0 overflow-hidden break-words rounded-2xl px-3 py-2 text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring'

function CollapsibleMessageBody({
  children,
  fadeFromClassName = 'from-surface-soft',
  maxHeightPx = MESSAGE_COLLAPSE_MAX_HEIGHT_PX,
}: {
  children: ReactNode
  /** Tailwind `from-*` matching the bubble background for the truncation fade. */
  fadeFromClassName?: string
  maxHeightPx?: number
}) {
  const contentRef = useRef<HTMLDivElement>(null)
  const [expanded, setExpanded] = useState(false)
  const [overflows, setOverflows] = useState(false)

  useLayoutEffect(() => {
    const el = contentRef.current
    if (!el) return
    let measurementPending = false

    const measure = () => {
      if (isAppSidebarResizing()) {
        measurementPending = true
        return
      }
      measurementPending = false
      setOverflows(el.scrollHeight > maxHeightPx + 1)
    }

    const measureAfterSidebarResize = () => {
      if (measurementPending) measure()
    }

    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, measureAfterSidebarResize)
    return () => {
      ro.disconnect()
      window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, measureAfterSidebarResize)
    }
  }, [maxHeightPx])

  const collapsed = overflows && !expanded

  return (
    <div className="relative min-w-0">
      <div
        ref={contentRef}
        className={cn('relative', collapsed && 'overflow-hidden')}
        style={collapsed ? { maxHeight: maxHeightPx } : undefined}
      >
        {children}
        {collapsed ? (
          <div
            className={cn(
              'pointer-events-none absolute inset-x-0 bottom-0 h-14 bg-gradient-to-t to-transparent',
              fadeFromClassName
            )}
            aria-hidden
          />
        ) : null}
      </div>
      {overflows ? (
        <button
          type="button"
          className="mt-2 inline-flex items-center gap-0.5 text-[13px] font-medium text-muted-foreground transition-colors hover:text-strong"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? 'Show less' : 'Show more'}
          {expanded ? (
            <HugeiconsIcon icon={ArrowUp01Icon} size={14} strokeWidth={2} aria-hidden />
          ) : (
            <HugeiconsIcon icon={ArrowDown01Icon} size={14} strokeWidth={2} aria-hidden />
          )}
        </button>
      ) : null}
    </div>
  )
}

function UserMessageCopyButton({ content }: { content: string }) {
  const [copyIconState, setCopyIconState] = useState<'a' | 'b'>('a')
  const copyRevertTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      if (copyRevertTimeoutRef.current !== null) {
        clearTimeout(copyRevertTimeoutRef.current)
      }
    }
  }, [])

  const handleCopy = useCallback(async () => {
    if (copyRevertTimeoutRef.current !== null) {
      clearTimeout(copyRevertTimeoutRef.current)
      copyRevertTimeoutRef.current = null
    }
    try {
      await copyTextToClipboard(content)
      setCopyIconState('b')
      copyRevertTimeoutRef.current = setTimeout(() => {
        setCopyIconState('a')
        copyRevertTimeoutRef.current = null
      }, 2000)
      toast.success('Copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Could not copy', {
        description: 'Clipboard permission may be blocked.',
      })
    }
  }, [content])

  return (
    <button
      type="button"
      aria-label={copyIconState === 'b' ? 'Copied' : 'Copy message'}
      className={userMessageToolbarButtonClass}
      disabled={content.length === 0}
      onClick={() => {
        void handleCopy()
      }}
    >
      <IconSwapPair
        state={copyIconState}
        iconA={<HugeiconsIcon icon={Copy01Icon} size={14} strokeWidth={1.5} aria-hidden />}
        iconB={
          <HugeiconsIcon icon={CheckmarkCircle01Icon} size={14} strokeWidth={1.5} aria-hidden />
        }
      />
    </button>
  )
}

function UserMessageContent({ msg }: { msg: ChatMessage }) {
  if (!msg.mentions?.length) {
    return <>{msg.content}</>
  }

  const parts: ReactNode[] = []
  let cursor = 0
  msg.mentions.forEach((mention, index) => {
    const token = `@${mention.label_snapshot}`
    const foundAt = msg.content.indexOf(token, cursor)
    if (foundAt === -1) return
    if (foundAt > cursor) {
      parts.push(msg.content.slice(cursor, foundAt))
    }
    parts.push(<ChatMentionPill key={`${mention.type}-${mention.id}-${index}`} mention={mention} />)
    cursor = foundAt + token.length
  })
  if (cursor < msg.content.length) {
    parts.push(msg.content.slice(cursor))
  }

  return <>{parts}</>
}

function UserMessageImages({ msg }: { msg: ChatMessage }) {
  const [activeImageIndex, setActiveImageIndex] = useState<number | null>(null)
  const images = msg.images
  if (!images?.length) return null
  return (
    <div
      data-user-message-images
      className="hide-scrollbar flex max-w-full flex-row-reverse self-end overflow-x-auto"
    >
      <div className="flex min-w-max items-end gap-2">
        {images.map((image, index) => (
          <UserMessageImage
            key={image.id}
            image={image}
            index={index}
            imageCount={images.length}
            activeImageIndex={activeImageIndex}
            setActiveImageIndex={setActiveImageIndex}
          />
        ))}
      </div>
    </div>
  )
}

function UserMessageImage({
  image,
  index,
  imageCount,
  activeImageIndex,
  setActiveImageIndex,
}: {
  image: ChatImageAttachment
  index: number
  imageCount: number
  activeImageIndex: number | null
  setActiveImageIndex: (index: number | null) => void
}) {
  const imageUrl = useChatAttachmentImageUrl(image)
  if (!imageUrl) {
    return <div className="size-20 rounded-[10px] bg-muted" aria-label={image.name} />
  }
  return (
    <ImagePreviewDialog
      src={imageUrl}
      alt={image.name}
      filename={image.name}
      open={activeImageIndex === index}
      onOpenChange={(open) => setActiveImageIndex(open ? index : null)}
      onPreviousImage={index === 0 ? undefined : () => setActiveImageIndex(index - 1)}
      onNextImage={index === imageCount - 1 ? undefined : () => setActiveImageIndex(index + 1)}
      disableOpenAnimation={imageCount > 1}
      triggerContent={
        <div
          className="size-20 cursor-pointer rounded-[10px] border border-foreground/[0.12] focus:outline-none focus-visible:ring-1 focus-visible:ring-subtle"
          // biome-ignore lint/a11y/useSemanticElements: recovered Codex image trigger is a focusable role=button div
          role="button"
          tabIndex={0}
          aria-label={image.name}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              setActiveImageIndex(index)
            }
          }}
        >
          <img src={imageUrl} alt={image.name} className="size-full rounded-[8px] object-cover" />
        </div>
      }
    />
  )
}

function UserMessageFiles({ msg }: { msg: ChatMessage }) {
  if (!msg.files?.length) return null
  return (
    <div className="flex w-full min-w-0 flex-col gap-2" data-user-message-files>
      {msg.files.map((file) => (
        <ChatSourceAttachment key={file.sourceId ?? file.id} file={file} />
      ))}
    </div>
  )
}

type SteeringUserMessage = Extract<RunTimelineItem, { kind: 'steering_user_message' }>

/**
 * Shared user-message primitive for a steering item inside the expanded
 * Working timeline. Collapsing Working removes the complete timeline slice.
 */
export const SteeringUserMessageBubble = memo(function SteeringUserMessageBubble({
  item,
}: {
  item: SteeringUserMessage
}) {
  const msg = {
    id: 0,
    role: 'user' as const,
    content: item.content,
    mentions: item.mentions,
    images: item.images,
    files: item.files,
    timestamp: item.timestamp ?? '',
  }

  const bubble = item.content ? (
    <div
      data-user-message-bubble
      // biome-ignore lint/a11y/noNoninteractiveTabindex: the recovered Codex user-message primitive is keyboard-focusable for its focus-visible action state
      tabIndex={0}
      className={userMessageBubbleClass}
    >
      <UserMessageContent msg={msg} />
    </div>
  ) : null
  const copyAction = <UserMessageCopyButton content={item.content} />

  return (
    <div
      className="group group/user-message flex w-full flex-col items-end justify-end gap-1"
      data-steering-user-message
      data-steering-status={item.status}
    >
      <div className="flex w-full min-w-0 flex-col items-end gap-2" data-user-message-content>
        <UserMessageImages msg={msg} />
        <UserMessageFiles msg={msg} />
        {bubble}
      </div>
      <div className="flex items-center gap-1">
        <div className="me-1 ms-1 flex items-center gap-2 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
          {copyAction}
        </div>
        <MessageTimestamp
          timestamp={msg.timestamp}
          className="ml-2 group-hover/user-message:opacity-100"
        />
      </div>
    </div>
  )
})

export const TranscriptRow = memo(function TranscriptRow({
  msg,
  onEditMessage,
}: TranscriptRowProps) {
  const isUser = msg.role === 'user'

  // User message — bubble on the right; copy below bubble, aligned to bottom-right; hover / focus-within.
  if (isUser) {
    return (
      <div className="flex w-full min-w-0 justify-end py-1">
        <div className="group group/user-message flex w-full min-w-0 flex-col items-end justify-end gap-1">
          <div className="flex w-full min-w-0 flex-col items-end gap-2" data-user-message-content>
            <UserMessageImages msg={msg} />
            <UserMessageFiles msg={msg} />
            {msg.content ? (
              <div data-user-message-bubble className={userMessageBubbleClass}>
                <CollapsibleMessageBody
                  key={msg.content}
                  fadeFromClassName="from-[var(--vestry-user-message-bubble-background)]"
                >
                  <div className="whitespace-pre-wrap">
                    <UserMessageContent msg={msg} />
                  </div>
                </CollapsibleMessageBody>
              </div>
            ) : null}
          </div>
          <div
            className={[
              'shrink-0',
              'opacity-0 transition-opacity duration-150',
              'pointer-events-none',
              'group-hover:pointer-events-auto group-hover:opacity-100',
              'group-focus-within:pointer-events-auto group-focus-within:opacity-100',
            ].join(' ')}
          >
            <div className="flex items-center gap-0">
              {msg.interactionId && onEditMessage ? (
                <button
                  type="button"
                  aria-label="Edit message"
                  className={userMessageToolbarButtonClass}
                  onClick={() => onEditMessage(msg.id)}
                >
                  <HugeiconsIcon icon={PencilEdit01Icon} size={14} strokeWidth={1.5} aria-hidden />
                </button>
              ) : null}
              <UserMessageCopyButton content={msg.content} />
              <MessageTimestamp
                timestamp={msg.timestamp}
                className="ml-2 group-hover/user-message:opacity-100"
              />
            </div>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="group/system-message py-1">
      <div className="max-w-5xl rounded-2xl border border-border bg-surface-soft px-4 py-3 text-[14px] leading-7 text-strong">
        <CollapsibleMessageBody key={msg.content}>
          <div className="whitespace-pre-wrap">{msg.content}</div>
        </CollapsibleMessageBody>
      </div>
      <div className="mt-1 flex max-w-5xl justify-end">
        <MessageTimestamp
          timestamp={msg.timestamp}
          className="group-hover/system-message:opacity-100"
        />
      </div>
    </div>
  )
})
