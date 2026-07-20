import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { VestrySelectionMenuShell } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { AccountPreviewCard } from './AccountPreviewCard'
import { useAccountPreview } from './accountPreviewApi'
import type { ChatMention } from './types'

/** Same width as `@` cascade preview panel. */
const PREVIEW_MENU_WIDTH_PX = 280
/** Header h-8 + separator + up to 3× h-8 rows + shell pt-1/pb-1. */
const PREVIEW_MENU_ESTIMATED_HEIGHT_PX = 168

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
    const viewportMargin = 8
    const gapFromTrigger = 8
    const spaceBelow = window.innerHeight - rect.bottom
    const placeAbove =
      spaceBelow < PREVIEW_MENU_ESTIMATED_HEIGHT_PX + gapFromTrigger + viewportMargin &&
      rect.top >= PREVIEW_MENU_ESTIMATED_HEIGHT_PX + gapFromTrigger + viewportMargin
    const left = Math.min(
      Math.max(viewportMargin, rect.left),
      window.innerWidth - PREVIEW_MENU_WIDTH_PX - viewportMargin
    )
    const top = placeAbove
      ? Math.max(viewportMargin, rect.top - PREVIEW_MENU_ESTIMATED_HEIGHT_PX - gapFromTrigger)
      : Math.min(
          window.innerHeight - PREVIEW_MENU_ESTIMATED_HEIGHT_PX - viewportMargin,
          rect.bottom + gapFromTrigger
        )
    return { left, top, placement: placeAbove ? 'top' : 'bottom', rect }
  }

  const previewFetching = previewQuery.isFetching && !previewQuery.data

  return (
    <span
      className="relative inline-flex align-middle"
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
          'group inline-flex max-w-full items-center rounded-full border-0 bg-transparent p-0 align-middle leading-none',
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
            // White + border shell; h-6 / 13px matches composer line box better than nested 0.92em + text-xs.
            'h-6 gap-1.5 px-2.5 text-[13px] font-normal leading-none transition-colors group-hover:border-zinc-300 group-hover:bg-zinc-50',
            unavailable && 'border-zinc-200/50 bg-zinc-50 text-zinc-400 group-hover:bg-zinc-50'
          )}
          logoClassName={cn('size-[15px]', unavailable && 'opacity-45 grayscale')}
          textClassName="max-w-[16rem]"
        />
      </button>
      {open && previewPosition
        ? createPortal(
            <VestrySelectionMenuShell
              className="fixed z-[100] w-[280px] pt-1 pb-1"
              style={{ left: previewPosition.left, top: previewPosition.top }}
              aria-label={`${label} preview`}
            >
              <AccountPreviewCard
                preview={previewQuery.data ?? undefined}
                labelSnapshot={mention.label_snapshot}
                unavailable={unavailable}
                pending={previewFetching}
              />
            </VestrySelectionMenuShell>,
            document.body
          )
        : null}
    </span>
  )
}
