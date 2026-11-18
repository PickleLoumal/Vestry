import { BudgetSpendingChart } from '@/components/budgeting/BudgetSpendingChart'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { cn } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { useSpendingForecast } from '@/shared/api/budgetPlan'
import type { SpendingForecastPoint } from '@/shared/api/generated/model'
import { currencyMoneyOptions } from '@/shared/currencyMoney'

const MONTH_LABEL_FORMATTER = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  timeZone: 'UTC',
})
const formatMonthLabel = (month: string) =>
  MONTH_LABEL_FORMATTER.format(new Date(`${month}-01T00:00:00Z`))

function ForecastTooltip({
  active,
  payload,
  currency,
  currentMonth,
}: {
  active?: boolean
  payload?: readonly { payload?: SpendingForecastPoint }[]
  currency: string
  currentMonth: string
}) {
  const day = payload?.[0]?.payload
  if (!active || !day) return null
  const amount = day.period_state === 'complete' ? day.actual_spend : day.forecast_total_spend
  return (
    <div className="rounded-lg border border-border-soft bg-background px-3 py-2 text-xs shadow-sm">
      <p>{day.month}</p>
      <p
        className={cn(
          'mt-1 tabular-nums',
          day.month >= currentMonth ? 'text-muted-foreground' : 'text-foreground'
        )}
      >
        {amount == null
          ? 'Unavailable'
          : moneyDisplayString(amount, currency, currencyMoneyOptions(currency))}
      </p>
    </div>
  )
}

export function AccountSpendingForecast({ account }: { account: AccountResponse }) {
  const query = useSpendingForecast(account.id)
  const monthly = query.data?.series.find((item) => item.scope === 'total')
  const loading = query.isPending
  const currency = query.data?.currency ?? account.currency_code
  const currentMonth = query.data?.current_month ?? ''
  const visibleMonths = monthly?.points ?? []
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
            ) : monthly?.projected_month_end_amount != null ? (
              <MoneyParts
                amount={monthly?.projected_month_end_amount}
                currency={currency}
                options={currencyMoneyOptions(currency)}
              />
            ) : (
              '—'
            )}
          </div>
          <p className="mt-2 vestry-type-small text-muted-foreground">
            {currentMonth ? formatMonthLabel(currentMonth) : ''} {currentMonth.slice(0, 4)}
          </p>
          {(loading || monthly?.projected_month_end_amount == null) && (
            <p className="mt-3 vestry-type-small text-muted-foreground">
              {loading ? 'Loading spending…' : 'Not enough spending history to estimate.'}
            </p>
          )}
        </div>
        {!loading && visibleMonths.some((month) => month.actual_spend != null) && (
          <div className="min-w-0 flex-1">
            <div
              className="ml-auto h-28"
              role="img"
              aria-label="Monthly spending: previous 6 months, current month and next 5 months"
            >
              <BudgetSpendingChart
                data={visibleMonths}
                today={currentMonth}
                pace={monthly?.average_spend ?? null}
                dateFormatter={formatMonthLabel}
                dateLabel={formatMonthLabel}
                tooltip={<ForecastTooltip currency={currency} currentMonth={currentMonth} />}
              />
            </div>
          </div>
        )}
      </VestryCard>
    </section>
  )
}
