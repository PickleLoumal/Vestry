import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import type { AiUsageTotals } from '@/shared/api/generated/model'
import { createContext, useContext } from 'react'

const AiCurrencyContext = createContext<{ currency: string | null; rate: number | null }>({
  currency: null,
  rate: null,
})
export const AiCurrencyProvider = AiCurrencyContext.Provider

function costDigits(amount: number): number {
  return amount !== 0 && Math.abs(amount) < 0.0001
    ? 6
    : amount !== 0 && Math.abs(amount) < 0.01
      ? 4
      : 2
}

/** USD is the accounting unit; the account's reporting currency is presentation. */
export function AiMoney({
  usd,
  className,
}: {
  usd: number | null | undefined
  className?: string
}) {
  const { currency, rate } = useContext(AiCurrencyContext)
  if (usd == null || !Number.isFinite(usd) || rate == null || !currency)
    return <span title="Amount or exchange rate unavailable">—</span>
  const amount = usd * rate
  const digits = costDigits(amount)
  return (
    <span className={className}>
      <MoneyParts
        amount={amount}
        currency={currency}
        options={{ minimumFractionDigits: digits, maximumFractionDigits: digits }}
      />
    </span>
  )
}

export type CostTotals = Partial<
  Pick<
    AiUsageTotals,
    | 'actual_cost_usd_ticks'
    | 'estimated_cost_usd_ticks'
    | 'actual_cost_requests'
    | 'estimated_cost_requests'
    | 'missing_cost_requests'
    | 'costed_requests'
  >
>

export function AiCostSummary({ totals }: { totals: CostTotals | undefined }) {
  const { currency, rate } = useContext(AiCurrencyContext)
  if (totals?.actual_cost_usd_ticks == null || totals.estimated_cost_usd_ticks == null)
    return <>—</>
  const actual = totals.actual_cost_usd_ticks / 10_000_000_000
  const estimated = totals.estimated_cost_usd_ticks / 10_000_000_000
  const missing = totals.missing_cost_requests ?? 0
  const total = totals.costed_requests === 0 && missing > 0 ? null : actual + estimated
  const detail =
    total == null
      ? 'Cost unavailable'
      : currency && rate != null
        ? `Cost ${moneyDisplayString(total * rate, currency, {
            minimumFractionDigits: costDigits(total * rate),
            maximumFractionDigits: costDigits(total * rate),
          })}${missing ? ` · Partial total: ${missing} unpriced` : ''}`
        : 'Exchange rate unavailable'
  return (
    <span title={detail}>
      <AiMoney usd={total} />
    </span>
  )
}
