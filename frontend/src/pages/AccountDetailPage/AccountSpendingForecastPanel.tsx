import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { cn } from '@/lib/utils'
import { DailyPaceChart } from '@/components/charts/daily-pace-chart'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import type { TransactionResponse } from '@/components/transactions/types'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import type { AccountResponse } from '@/shared/api'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { useMemo } from 'react'
import { monthlySpendingForecast } from './calculateSpendingForecast'

const MONTH_LABEL_FORMATTER = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' })
const formatMonthLabel = (month: string) => MONTH_LABEL_FORMATTER.format(new Date(`${month}-01T00:00:00Z`))

function ForecastTooltip({
  active,
  payload,
  currency,
  currentMonth,
}: {
  active?: boolean
  payload?: readonly { payload?: { date: string; actual: number | null; projected: number | null } }[]
  currency: string
  currentMonth: string
}) {
  const day = payload?.[0]?.payload
  if (!active || !day) return null
  return (
    <div className="rounded-lg border border-border-soft bg-background px-3 py-2 text-xs shadow-sm">
      <p>
        {day.date}
      </p>
      <p className={cn('mt-1 tabular-nums', day.date >= currentMonth ? 'text-muted-foreground' : 'text-foreground')}>
        {day.actual == null || day.projected == null ? 'Unavailable' : moneyDisplayString(day.actual + day.projected, currency, currencyMoneyOptions(currency))}
      </p>
    </div>
  )
}

export function AccountSpendingForecast({
  account,
  transactions,
  loading,
  statements = [],
}: {
  account: AccountResponse
  transactions: TransactionResponse[]
  statements?: CreditCardStatementResponse[]
  loading: boolean
}) {
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const monthly = useMemo(() => monthlySpendingForecast(account, transactions, today, statements),
    [account, transactions, today, statements])
  const currentMonth = today.slice(0, 7)
  const visibleMonths = monthly.months
  const chartWindowDays = new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)), 0)).getUTCDate()
  return (
    <section
      aria-labelledby="account-spending-forecast-heading"
      className="mb-8 flex min-w-0 flex-col"
    >
      <VestryCard
        padding="md"
        className={cn(
          OVERVIEW_OUTER_CARD_SHADOW_CLASS,
          'flex flex-col gap-6 xl:flex-row xl:items-center'
        )}
      >
        <div className="shrink-0 xl:w-[38%]">
          <OverviewSectionTitle id="account-spending-forecast-heading" className="mb-2 pl-0">
            Projected monthly spending
          </OverviewSectionTitle>
          <div className="text-2xl font-normal tracking-tight tabular-nums">
            {loading ? (
              '…'
            ) : monthly.projectedSpending != null ? (
              <MoneyParts
                amount={monthly.projectedSpending}
                currency={account.currency_code}
                options={currencyMoneyOptions(account.currency_code)}
              />
            ) : (
              '—'
            )}
          </div>
          <p className="mt-2 vestry-type-small text-muted-foreground">
            {formatMonthLabel(currentMonth)} {currentMonth.slice(0, 4)}
          </p>
          {(loading || monthly.projectedSpending == null) && (
            <p className="mt-3 vestry-type-small text-muted-foreground">
              {loading ? 'Loading spending…' : 'Not enough spending history to estimate.'}
            </p>
          )}
        </div>
        {!loading && visibleMonths.some(month => month.actual != null) && (
          <div className="min-w-0 flex-1">
            <div
              className="ml-auto h-28"
              style={{ width: `${Math.min(1, visibleMonths.length / chartWindowDays) * 100}%` }}
              role="img"
              aria-label="Monthly spending: previous 5 months, current month and next 5 months"
            >
              <DailyPaceChart
                data={visibleMonths}
                actualKey="actual"
                projectedKey="projected"
                today={currentMonth}
                pace={monthly.monthlyEstimate}
                showDateAxis
                dateAxisPosition="top"
                dateFormatter={formatMonthLabel}
                spacedDateTicks
                dateAxisForeground
                blueToday
                tooltip={<ForecastTooltip currency={account.currency_code} currentMonth={currentMonth} />}
              />
            </div>
          </div>
        )}
      </VestryCard>
    </section>
  )
}
