import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import {
  VESTRY_ACCOUNT_PILL_SM_METRICS,
  VestryAccountLast4,
} from '@/components/accounts/VestryAccountPill'
import { useAccountPreview } from '@/components/accounts/accountPreviewApi'
import { cn } from '@/lib/utils'
import { useNavigate } from 'react-router'
import type { AccountChatMention } from './types'

export function AccountMentionPill({
  mention,
  disabled = false,
  labelClassName,
  compact = false,
  iconOnly = false,
}: {
  mention: AccountChatMention
  disabled?: boolean
  labelClassName?: string
  compact?: boolean
  iconOnly?: boolean
}) {
  const navigate = useNavigate()
  const previewQuery = useAccountPreview(mention.id, false)
  const unavailable = disabled
  const account = previewQuery.data?.account
  const label = account?.name ?? mention.label_snapshot
  const cardNetwork = account?.card_network ?? mention.card_network ?? null
  const cardLast4 = account?.card_last4 ?? mention.card_last4 ?? null
  return (
    <span className="relative inline-flex max-w-full align-middle">
      <button
        type="button"
        disabled={unavailable}
        onClick={(event) => {
          event.preventDefault()
          event.stopPropagation()
          navigate(`/accounts/${encodeURIComponent(mention.id)}`)
        }}
        className={cn(
          'inline-flex max-w-full items-center gap-1.5 border-0 bg-transparent p-0 align-middle font-medium leading-[inherit] text-inherit',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2',
          unavailable && 'cursor-not-allowed text-subtle focus-visible:ring-border'
        )}
        data-account-mention-id={mention.id}
        aria-label={`Account ${label}`}
        title={iconOnly ? label : undefined}
        style={compact ? { gap: VESTRY_ACCOUNT_PILL_SM_METRICS.gap } : undefined}
      >
        <span className={cn('inline-flex shrink-0', unavailable && 'opacity-45 grayscale')}>
          <AccountCardThumbnail
            account={{ id: mention.id, name: label, card_network: cardNetwork }}
            width={compact ? 20 : 24}
          />
        </span>
        {!iconOnly && (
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
                    fontWeight: `calc(${VESTRY_ACCOUNT_PILL_SM_METRICS.fontWeight} + var(--vestry-font-weight-offset, 0))`,
                  }
                : undefined
            }
          >
            {label}
          </span>
        )}
        {!iconOnly && <VestryAccountLast4 cardLast4={cardLast4} />}
      </button>
    </span>
  )
}
