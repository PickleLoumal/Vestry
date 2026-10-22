import type {
  MarketQuote,
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { SubscriptionAmountStack } from './SubscriptionAmountStack'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
function ordinalDay(day: number): string {
  const remainder100 = day % 100
  if (remainder100 >= 11 && remainder100 <= 13) return `${day}th`
  if (day % 10 === 1) return `${day}st`
  if (day % 10 === 2) return `${day}nd`
  if (day % 10 === 3) return `${day}rd`
  return `${day}th`
}

export function subscriptionPaymentDateLabel(dateKey: string): string {
  const [year, month, day] = dateKey.split('-').map(Number)
  if (!year || !month || !day) return dateKey
  const monthLabel = new Intl.DateTimeFormat('en-US', { month: 'long' }).format(
    new Date(year, month - 1, day)
  )
  return `${ordinalDay(day)}, ${monthLabel}`
}

export function SubscriptionPaymentRow({
  subscription: s,
  paymentDate,
  occurrence,
  baseCurrency,
  fxRates,
  onSelect,
  inert = false,
  separators = true,
  actionLabel = 'Preview',
  amountPresentation = 'inline',
}: {
  subscription: SubscriptionResponse
  paymentDate: string
  occurrence?: Pick<SubscriptionOccurrenceResponse, 'amount' | 'currency'>
  baseCurrency: string
  fxRates?: MarketQuote[]
  inert?: boolean
  onSelect: (subscription: SubscriptionResponse) => void
  separators?: boolean
  actionLabel?: string
  amountPresentation?: 'inline' | 'tag'
}) {
  return (
    <li
      inert={inert}
      aria-hidden={inert || undefined}
      className={separators ? 'border-t border-border-soft first:border-t-0' : undefined}
    >
      <button
        type="button"
        aria-label={`${actionLabel} ${s.name} subscription`}
        className="-mx-3 flex w-[calc(100%+1.5rem)] min-w-0 items-center gap-3 rounded-md px-3 py-3 text-left transition-colors hover:bg-surface-soft/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        onClick={() => onSelect(s)}
      >
        <SubscriptionBrandMark
          name={s.name}
          sourceUrl={s.source_url}
          iconSource={s.icon_source}
          iconUrl={s.icon_url}
          size="sm"
          dimmed={!s.active}
        />
        <div className="vestry-type-small flex min-w-0 flex-1 items-center gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <span className="min-w-0 truncate text-[13px] font-medium leading-tight text-foreground">
              {s.name}
            </span>
            <span className="flex shrink-0 items-center gap-1 text-muted-foreground">
              <HugeiconsIcon
                icon={RepeatIcon}
                size={12}
                strokeWidth={1.7}
                className="shrink-0 text-subtle"
                aria-hidden
              />
              <span>{subscriptionPaymentDateLabel(paymentDate)}</span>
            </span>
          </div>
          <div className="ms-auto shrink-0 text-muted-foreground">
            <SubscriptionAmountStack
              presentation={amountPresentation}
              subscription={occurrence ?? s}
              baseCurrency={baseCurrency}
              fxRates={fxRates}
            />
          </div>
        </div>
      </button>
    </li>
  )
}
