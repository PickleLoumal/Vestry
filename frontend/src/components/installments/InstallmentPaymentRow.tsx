import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { SubscriptionAmountStack } from '@/components/subscriptions/SubscriptionAmountStack'
import { subscriptionPaymentDateLabel } from '@/components/subscriptions/SubscriptionPaymentRow'
import type {
  InstallmentResponse,
  MarketQuote,
} from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ComponentProps } from 'react'

export function InstallmentPaymentRow({
  installment,
  account,
  paymentDate,
  paymentNumber,
  amount,
  currency,
  baseCurrency,
  fxRates,
  onSelect,
  inert = false,
}: {
  installment: InstallmentResponse
  account: ComponentProps<typeof AccountCardThumbnail>['account']
  paymentDate: string
  paymentNumber: number | null
  amount: number | string
  currency: string
  baseCurrency: string
  fxRates?: MarketQuote[]
  inert?: boolean
  onSelect: (installment: InstallmentResponse) => void
}) {
  return (
    <li
      inert={inert}
      aria-hidden={inert || undefined}
      className="border-t border-border-soft first:border-t-0"
    >
      <button
        type="button"
        aria-label={`Preview ${installment.name} installment`}
        className="-mx-3 flex w-[calc(100%+1.5rem)] min-w-0 items-center gap-3 rounded-md px-3 py-3 text-left transition-colors hover:bg-surface-soft/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        onClick={() => onSelect(installment)}
      >
        <span
          title={account.name || undefined}
          className="flex size-6 shrink-0 items-center justify-center"
        >
          <AccountCardThumbnail account={account} width={24} />
        </span>
        <div className="vestry-type-small flex min-w-0 flex-1 items-center gap-3">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className="min-w-0 truncate text-[13px] font-medium leading-tight text-foreground">
              {installment.name}
            </span>
            {paymentNumber != null ? (
              <span
                aria-label={`Installment progress: ${paymentNumber} of ${installment.installments_total}`}
                className="shrink-0 text-[11px] tabular-nums text-muted-foreground"
              >
                {paymentNumber}/{installment.installments_total}
              </span>
            ) : null}
            <span className="flex shrink-0 items-center gap-1 text-muted-foreground">
              <HugeiconsIcon
                icon={RepeatIcon}
                size={12}
                strokeWidth={1.7}
                className="shrink-0 text-subtle"
                aria-hidden
              />
              <time dateTime={paymentDate}>{subscriptionPaymentDateLabel(paymentDate)}</time>
            </span>
          </div>
          <div className="ms-auto shrink-0 text-muted-foreground">
            <SubscriptionAmountStack
              subscription={{ amount, currency }}
              baseCurrency={baseCurrency}
              fxRates={fxRates}
            />
          </div>
        </div>
      </button>
    </li>
  )
}
