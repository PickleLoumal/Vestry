import { ArrowDown01Icon, ArrowUp01Icon } from '@/components/common/sharpArrowIcons'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { cn } from '@/lib/utils'
import { CheckmarkCircle01Icon, Copy01Icon, PencilEdit01Icon } from '@hugeicons/core-free-icons'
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
import { copyTextToClipboard } from './clipboard'
import { ChatMentionPill } from './mentions/ChatMentionPill'
import type { ChatMessage } from './types'

interface TranscriptRowProps {
  msg: ChatMessage
  onEditMessage?: (messageId: number) => void
}

/** Collapsed bubble height before Show more — ~10–12 lines at chat body size. */
const MESSAGE_COLLAPSE_MAX_HEIGHT_PX = 240

const userMessageToolbarButtonClass =
  'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors disabled:cursor-not-allowed disabled:opacity-50 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700'

function CollapsibleMessageBody({
  children,
  fadeFromClassName = 'from-zinc-50',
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
          className="mt-2 inline-flex items-center gap-0.5 text-[13px] font-medium text-zinc-500 transition-colors hover:text-zinc-800"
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
      toast.success('Copied', { description: 'Message is on the clipboard.' })
    } catch {
      toast.error('Could not copy', { description: 'Clipboard permission may be blocked.' })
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

export const TranscriptRow = memo(function TranscriptRow({
  msg,
  onEditMessage,
}: TranscriptRowProps) {
  const isUser = msg.role === 'user'

  // User message — bubble on the right; copy below bubble, aligned to bottom-right; hover / focus-within.
  if (isUser) {
    return (
      <div className="flex justify-end py-1">
        <div className="group flex min-w-0 max-w-4xl flex-col items-end gap-1">
          <div className="w-fit max-w-full rounded-2xl bg-zinc-50 px-3.5 py-2.5">
            <CollapsibleMessageBody key={msg.content}>
              <div className="text-left text-[15px] font-normal leading-relaxed whitespace-pre-wrap text-zinc-900">
                <UserMessageContent msg={msg} />
              </div>
            </CollapsibleMessageBody>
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
            </div>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="py-1">
      <div className="max-w-5xl rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-[14px] leading-7 text-zinc-700">
        <CollapsibleMessageBody key={msg.content}>
          <div className="whitespace-pre-wrap">{msg.content}</div>
        </CollapsibleMessageBody>
      </div>
    </div>
  )
})
