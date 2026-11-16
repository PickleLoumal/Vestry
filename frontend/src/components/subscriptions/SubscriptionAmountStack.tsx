import { MoneyParts } from '@/components/common/MoneyParts'
import { cn } from '@/lib/utils'
import '@/components/ui/holdings-table.css'
import type { MarketQuote } from '@/shared/api/generated/model'
import { convertDisplayMoneyAmount, normalizeCurrencyCode } from './currency'

const PAYMENT_MONEY_OPTIONS = { minimumFractionDigits: 0, maximumFractionDigits: 2 } as const

export type SubscriptionAmount = { amount: number | string; currency: string }

export interface SubscriptionAmountDisplay {
  mainAmount: number | string
  mainCurrency: string
  originalAmount: number | string
  originalCurrency: string
  showOriginal: boolean
}

export function resolveSubscriptionAmountDisplay(
  subscription: SubscriptionAmount,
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
    }
  }

  const convertedAmount = convertDisplayMoneyAmount(
    Number(subscription.amount),
    originalCurrency,
    mainCurrency,
    fxRates
  )

  return {
    mainAmount: convertedAmount ?? subscription.amount,
    mainCurrency: convertedAmount === null ? originalCurrency : mainCurrency,
    originalAmount: subscription.amount,
    originalCurrency,
    showOriginal: convertedAmount !== null,
  }
}

export function SubscriptionAmountStack({
  subscription,
  baseCurrency,
  fxRates,
  presentation = 'inline',
}: {
  subscription: SubscriptionAmount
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
            presentation === 'tag' ? 'order-2 vestry-holdings-account' : 'text-[10px] text-subtle'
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
        <MoneyParts
          amount={amount.mainAmount}
          currency={amount.mainCurrency}
          options={PAYMENT_MONEY_OPTIONS}
        />
      </span>
    </span>
  )
}
