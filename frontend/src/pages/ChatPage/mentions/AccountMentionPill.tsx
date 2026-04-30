import { cn } from '@/lib/utils'
import { Landmark } from 'lucide-react'
import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { AccountPreviewCard } from './AccountPreviewCard'
import { useAccountPreview } from './accountPreviewApi'
import type { ChatMention } from './types'

export function AccountMentionPill({
  mention,
  disabled = false,
}: {
  mention: ChatMention
  disabled?: boolean
}) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [previewPosition, setPreviewPosition] = useState<{ left: number; top: number } | null>(null)
  const triggerRef = useRef<HTMLButtonElement | null>(null)
  const previewQuery = useAccountPreview(mention.id, open && !disabled)
  const unavailable = disabled || previewQuery.isError
  const label = previewQuery.data?.account.name ?? mention.label_snapshot
  const computePreviewPosition = () => {
    const rect = triggerRef.current?.getBoundingClientRect()
    if (!rect) return null
    const estimatedWidth = 336
    /** Tight envelope for AccountPreviewCard (≤3 txn rows); overestimate → preview sits too high vs pill */
    const estimatedHeight = 240
    const viewportMargin = 8
    const gapFromTrigger = 8
    const spaceBelow = window.innerHeight - rect.bottom
    const placeAbove =
      spaceBelow < estimatedHeight + gapFromTrigger + viewportMargin &&
      rect.top >= estimatedHeight + gapFromTrigger + viewportMargin
    const left = Math.min(
      Math.max(viewportMargin, rect.left),
      window.innerWidth - estimatedWidth - viewportMargin
    )
    const top = placeAbove
      ? Math.max(viewportMargin, rect.top - estimatedHeight - gapFromTrigger)
      : Math.min(
          window.innerHeight - estimatedHeight - viewportMargin,
          rect.bottom + gapFromTrigger
        )
    return { left, top, placement: placeAbove ? 'top' : 'bottom', rect }
  }

  return (
    <span
      className="relative inline-flex align-baseline"
      onMouseEnter={() => {
        const nextPosition = computePreviewPosition()
        if (nextPosition) {
          setPreviewPosition({ left: nextPosition.left, top: nextPosition.top })
        }
        setOpen(true)
      }}
      onMouseLeave={() => {
        setOpen(false)
        setPreviewPosition(null)
      }}
      onFocus={() => {
        const nextPosition = computePreviewPosition()
        if (nextPosition) {
          setPreviewPosition({ left: nextPosition.left, top: nextPosition.top })
        }
        setOpen(true)
      }}
      onBlur={() => {
        setOpen(false)
        setPreviewPosition(null)
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        disabled={unavailable}
        onClick={(event) => {
          event.preventDefault()
          event.stopPropagation()
          if (!unavailable) {
            navigate(`/accounts/${encodeURIComponent(mention.id)}`)
          }
        }}
        className={cn(
          'inline-flex items-center gap-1 rounded-md border-0 py-[5px] pl-1.5 pr-2 text-[0.92em] leading-none',
          'bg-zinc-100 text-zinc-900 hover:bg-zinc-200/70',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2',
          unavailable &&
            'cursor-not-allowed bg-zinc-50 text-zinc-400 hover:bg-zinc-50 focus-visible:ring-zinc-200'
        )}
        data-account-mention-id={mention.id}
        aria-label={`Account ${label}`}
      >
        <Landmark
          aria-hidden="true"
          className={cn('size-3.5 shrink-0', unavailable ? 'text-zinc-400' : 'text-zinc-500')}
          strokeWidth={1.5}
        />
        <span className="min-w-0 max-w-[16rem] truncate">{label}</span>
      </button>
      {open && previewPosition
        ? createPortal(
            <span
              className="fixed z-[100]"
              style={{ left: previewPosition.left, top: previewPosition.top }}
            >
              <AccountPreviewCard
                preview={previewQuery.data}
                labelSnapshot={mention.label_snapshot}
                unavailable={unavailable}
              />
            </span>,
            document.body
          )
        : null}
    </span>
  )
}
