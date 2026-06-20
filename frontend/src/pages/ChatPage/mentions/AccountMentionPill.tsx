import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { cn } from '@/lib/utils'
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
  const account = previewQuery.data?.account
  const label = account?.name ?? mention.label_snapshot
  const cardNetwork = account?.card_network ?? mention.card_network ?? null
  const cardLast4 = account?.card_last4 ?? mention.card_last4 ?? null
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
          'group inline-flex max-w-full items-center rounded-full border-0 bg-transparent p-0 text-[0.92em] leading-none',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2',
          unavailable && 'cursor-not-allowed focus-visible:ring-zinc-200'
        )}
        data-account-mention-id={mention.id}
        aria-label={`Account ${label}`}
      >
        <AccountCardPill
          variant="account"
          value={label}
          accountName={label}
          cardLast4={cardLast4}
          network={cardNetwork}
          size="sm"
          fallbackToText={false}
          className={cn(
            'border-0 bg-zinc-100 py-[5px] pl-1.5 pr-2 text-[0.92em] leading-none transition-colors group-hover:bg-zinc-200/70',
            unavailable && 'bg-zinc-50 text-zinc-400 group-hover:bg-zinc-50'
          )}
          logoClassName={cn(unavailable && 'opacity-45 grayscale')}
          textClassName="max-w-[16rem]"
        />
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
