import { MoneyParts } from '@/components/common/MoneyParts'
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
}: {
  subscription: Pick<SubscriptionResponse, 'amount' | 'currency'>
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
}) {
  const amount = resolveSubscriptionAmountDisplay(subscription, baseCurrency, fxRates)

  return (
    <span className="flex shrink-0 items-baseline justify-end gap-1.5 text-right tabular-nums">
      {amount.showOriginal ? (
        <span className="text-[10px] text-zinc-400">
          <MoneyParts
            amount={amount.originalAmount}
            currency={amount.originalCurrency}
            options={PAYMENT_MONEY_OPTIONS}
          />
        </span>
      ) : null}
      <span className="text-[12px] text-foreground">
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
