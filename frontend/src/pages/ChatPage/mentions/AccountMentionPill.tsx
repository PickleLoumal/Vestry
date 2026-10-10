import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountCardDialog, type AccountCardSelection } from '@/components/accounts/AccountCardDialog'
import {
  VESTRY_ACCOUNT_PILL_SM_METRICS,
  VestryAccountLast4,
} from '@/components/accounts/VestryAccountPill'
import { useAccountPreview } from '@/components/accounts/accountPreviewApi'
import { cn } from '@/lib/utils'
import { useRef, useState } from 'react'
import { toast } from 'sonner'
import type { AccountChatMention } from './types'

export function AccountMentionPill({
  mention,
  disabled = false,
  labelClassName,
  compact = false,
}: {
  mention: AccountChatMention
  disabled?: boolean
  labelClassName?: string
  compact?: boolean
}) {
  const [selection, setSelection] = useState<AccountCardSelection | null>(null)
  const [opening, setOpening] = useState(false)
  const triggerRef = useRef<HTMLButtonElement | null>(null)
  const previewQuery = useAccountPreview(mention.id, false)
  const unavailable = disabled
  const account = previewQuery.data?.account
  const label = account?.name ?? mention.label_snapshot
  const cardNetwork = account?.card_network ?? mention.card_network ?? null
  const cardLast4 = account?.card_last4 ?? mention.card_last4 ?? null
  return (
    <span className="relative inline-flex max-w-full align-middle">
      <button
        ref={triggerRef}
        type="button"
        disabled={unavailable}
        aria-haspopup="dialog"
        aria-expanded={!!selection}
        aria-busy={opening}
        onClick={async (event) => {
          event.preventDefault()
          event.stopPropagation()
          if (unavailable || opening) return
          setOpening(true)
          const result = await previewQuery.refetch()
          const trigger = triggerRef.current
          if (!trigger?.isConnected) return
          setOpening(false)
          if (result.isError || !result.data?.account) {
            toast.error('Unable to open account. Please try again.')
            return
          }
          const rect = trigger.querySelector('[data-card-thumbnail]')?.getBoundingClientRect()
          setSelection({
            account: result.data.account,
            width: 371,
            trigger,
            origin: rect ? {
              accountId: mention.id,
              left: rect.left,
              top: rect.top,
              width: rect.width,
              height: rect.height,
            } : undefined,
          })
        }}
        className={cn(
          'inline-flex max-w-full items-center gap-1.5 border-0 bg-transparent p-0 align-middle font-medium leading-[inherit] text-inherit',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2',
          unavailable && 'cursor-not-allowed text-subtle focus-visible:ring-border'
        )}
        data-account-mention-id={mention.id}
        aria-label={`Account ${label}`}
        style={compact ? { gap: VESTRY_ACCOUNT_PILL_SM_METRICS.gap } : undefined}
      >
        <span className={cn('inline-flex shrink-0', unavailable && 'opacity-45 grayscale')}>
          <AccountCardThumbnail
            account={{ id: mention.id, name: label, card_network: cardNetwork }}
            width={compact ? 20 : 24}
          />
        </span>
        <span
          className={cn(
            'min-w-0 max-w-[16rem] truncate',
            !compact && 'font-semibold',
            labelClassName
          )}
          style={
            compact
              ? {
                  fontFamily: 'var(--font-sans)',
                  fontSize: VESTRY_ACCOUNT_PILL_SM_METRICS.fontSize,
                  lineHeight: `${VESTRY_ACCOUNT_PILL_SM_METRICS.lineHeight}px`,
                  fontWeight: VESTRY_ACCOUNT_PILL_SM_METRICS.fontWeight,
                }
              : undefined
          }
        >
          {label}
        </span>
        <VestryAccountLast4 cardLast4={cardLast4} />
      </button>
      <AccountCardDialog selection={selection} onClose={() => setSelection(null)} />
    </span>
  )
}
