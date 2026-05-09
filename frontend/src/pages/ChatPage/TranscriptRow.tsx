import { IconSwapPair } from '@/components/ui/icon-swap'
import { Check, Copy, Pencil } from 'lucide-react'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { copyTextToClipboard } from './clipboard'
import { AccountMentionPill } from './mentions/AccountMentionPill'
import type { ChatMessage } from './types'

interface TranscriptRowProps {
  msg: ChatMessage
  onEditMessage?: (messageId: number) => void
}

const userMessageToolbarButtonClass =
  'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors disabled:cursor-not-allowed disabled:opacity-50 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700'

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
        iconA={<Copy className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden />}
        iconB={<Check className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden />}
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
    parts.push(<AccountMentionPill key={`${mention.id}-${index}`} mention={mention} />)
    cursor = foundAt + token.length
  })
  if (cursor < msg.content.length) {
    parts.push(msg.content.slice(cursor))
  }

  return <>{parts}</>
}

export const TranscriptRow = ({ msg, onEditMessage }: TranscriptRowProps) => {
  const isUser = msg.role === 'user'

  // User message — bubble on the right; copy below bubble, aligned to bottom-right; hover / focus-within.
  if (isUser) {
    return (
      <div className="flex justify-end py-1">
        <div className="group flex min-w-0 max-w-4xl flex-col items-end gap-1">
          <div className="w-fit max-w-full rounded-2xl bg-zinc-50 px-4 py-3">
            <div className="text-left text-[16px] font-normal leading-relaxed whitespace-pre-wrap text-zinc-900">
              <UserMessageContent msg={msg} />
            </div>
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
                  <Pencil className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden />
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
      <div className="max-w-5xl whitespace-pre-wrap rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-[15px] leading-7 text-zinc-700">
        {msg.content}
      </div>
    </div>
  )
}
