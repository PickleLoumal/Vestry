import { MoneyParts } from '@/components/common/MoneyParts'
import { cn } from '@/lib/utils'
import '@/components/ui/holdings-table.css'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { convertMoneyAmount, normalizeCurrencyCode } from './currency'

const PAYMENT_MONEY_OPTIONS = { minimumFractionDigits: 0, maximumFractionDigits: 2 } as const

export interface SubscriptionAmountDisplay {
  mainAmount: number | null
  mainCurrency: string
  originalAmount: number
  originalCurrency: string
  showOriginal: boolean
  isFxPending: boolean
}

export function resolveSubscriptionAmountDisplay(
  subscription: Pick<SubscriptionResponse, 'amount' | 'currency'>,
  baseCurrency: string,
  fxRates: MarketQuote[] | undefined
): SubscriptionAmountDisplay {
  const originalCurrency = normalizeCurrencyCode(subscription.currency)
  if (!originalCurrency) throw new Error('Subscription currency is required')
  const mainCurrency = normalizeCurrencyCode(baseCurrency) || originalCurrency
  const isForeign = originalCurrency !== mainCurrency

  if (!isForeign) {
    return {
      mainAmount: subscription.amount,
      mainCurrency,
      originalAmount: subscription.amount,
      originalCurrency,
      showOriginal: false,
      isFxPending: false,
    }
  }

  const convertedAmount = convertMoneyAmount(
    subscription.amount,
    originalCurrency,
    mainCurrency,
    fxRates
  )

  return {
    mainAmount: convertedAmount,
    mainCurrency,
    originalAmount: subscription.amount,
    originalCurrency,
    showOriginal: true,
    isFxPending: convertedAmount === null,
  }
}

export function SubscriptionAmountStack({
  subscription,
  baseCurrency,
  fxRates,
  presentation = 'inline',
}: {
  subscription: Pick<SubscriptionResponse, 'amount' | 'currency'>
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
  presentation?: 'inline' | 'tag'
}) {
  const amount = resolveSubscriptionAmountDisplay(subscription, baseCurrency, fxRates)

  return (
    <span
      className={cn(
        'flex shrink-0 items-baseline justify-end gap-1.5 text-right tabular-nums',
        presentation === 'tag' && 'vestry-type-normal text-foreground [--holdings-unit:1px]'
      )}
    >
      {amount.showOriginal ? (
        <span
          className={
            presentation === 'tag' ? 'order-2 vestry-holdings-account' : 'text-[10px] text-zinc-400'
          }
        >
          <MoneyParts
            amount={amount.originalAmount}
            currency={amount.originalCurrency}
            options={PAYMENT_MONEY_OPTIONS}
          />
        </span>
      ) : null}
      <span
        className={presentation === 'tag' ? 'vestry-holdings-total' : 'text-[12px] text-foreground'}
      >
        {amount.mainAmount === null ? (
          'FX pending'
        ) : (
          <MoneyParts
            amount={amount.mainAmount}
            currency={amount.mainCurrency}
            options={PAYMENT_MONEY_OPTIONS}
          />
        )}
      </span>
    </span>
  )
}
