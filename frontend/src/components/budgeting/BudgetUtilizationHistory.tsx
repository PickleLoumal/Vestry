import { useBudgetUtilizationHistory } from '@/components/budgeting/useBudgetUtilizationHistory'
import { DailyPaceChart } from '@/components/charts/daily-pace-chart'
import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import {
  type BudgetSpendingRow,
  buildBudgetSpendingProjection,
  shiftBudgetMonth,
} from './budgetHistoryProjection'

const shortMonth = (month: string) =>
  new Intl.DateTimeFormat('en-US', {
    month: 'short',
    timeZone: 'UTC',
  }).format(new Date(`${month}-01T00:00:00Z`))
const longMonth = (month: string) => `${shortMonth(month)} ${month.slice(0, 4)}`

function HistoryTooltip({
  active,
  payload,
  currentMonth,
}: {
  active?: boolean
  payload?: readonly { payload?: BudgetSpendingRow }[]
  currentMonth: string
}) {
  const row = payload?.[0]?.payload
  if (!active || !row) return null
  const future = row.date > currentMonth
  return (
    <div className="min-w-44 rounded-lg border border-border-soft bg-background px-3 py-2 text-xs shadow-sm">
      <p className="mb-2 font-medium">
        {longMonth(row.date)}
        {row.date === currentMonth ? ' · MTD' : ''}
      </p>
      {row.actual != null && (
        <p className="flex justify-between gap-5">
          <span className="text-muted-foreground">Spent</span>
          <MoneyParts amount={row.actual} currency={row.currency} />
        </p>
      )}
      {row.projected != null ? (
        <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
          <span>{future ? 'Projected' : 'Projected month end'}</span>
          <MoneyParts amount={(row.actual ?? 0) + row.projected} currency={row.currency} />
        </p>
      ) : future || row.date === currentMonth ? (
        <p className="mt-1 text-muted-foreground">Projection unavailable</p>
      ) : null}
      {future && row.projected != null && (
        <p className="mt-2 text-muted-foreground">Based on completed-month average</p>
      )}
      {!future && row.actual == null && (
        <p className="text-muted-foreground">Spending unavailable</p>
      )}
      {row.point?.totalAmount != null && (
        <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
          <span>{row.point.budgetAssumed ? 'Assumed budget' : 'Budget'}</span>
          <MoneyParts amount={row.point.totalAmount} currency={row.currency} />
        </p>
      )}
    </div>
  )
}

export function BudgetUtilizationHistory({
  timezone,
  onSelectMonth,
  className,
}: {
  timezone: string
  selectedMonth: string
  onSelectMonth: (month: string) => void
  className?: string
}) {
  const today = useLocalDateKey(timezone)
  const currentMonth = today.slice(0, 7)
  const { points, isLoading, isError, averageSpent } = useBudgetUtilizationHistory({
    timezone,
    startDate: `${shiftBudgetMonth(currentMonth, -6)}-01`,
    endDate: today,
  })
  // Shares the page's query cache, and remains anchored to today when another month is selected.
  const currentPlanQuery = useBudgetPlan(currentMonth, { asOfDate: today })
  const currentPlan =
    !currentPlanQuery.isError && currentPlanQuery.data?.availability === 'available'
      ? currentPlanQuery.data
      : null
  const rows = buildBudgetSpendingProjection(currentMonth, points, currentPlan, averageSpent)
  const currency = rows.find((row) => row.currency != null)?.currency ?? null

  return (
    <section className={cn('min-w-0', className)} aria-labelledby="budgeting-history-heading">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <OverviewSectionTitle id="budgeting-history-heading" className="mb-0">
          Budget history
        </OverviewSectionTitle>
        <span className="vestry-type-small text-muted-foreground">
          {longMonth(rows[0].date)} – {longMonth(rows[11].date)}
        </span>
      </div>
      <MetricCard
        padding="md"
        className={cn('relative w-full', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}
        contentClassName="p-5"
      >
        {isLoading ? (
          <Skeleton className="h-44 w-full rounded-lg" />
        ) : isError ? (
          <p className="text-sm text-muted-foreground">Could not load budget history.</p>
        ) : (
          <>
            <figure
              className="h-44 w-full"
              aria-label="Monthly spending: previous 6 months, current month and next 5 months"
            >
              <DailyPaceChart
                data={rows}
                actualKey="actual"
                projectedKey="projected"
                today={currentMonth}
                pace={averageSpent}
                blueToday
                showDateAxis
                allDateTicks
                dateFormatter={shortMonth}
                onSelectDate={onSelectMonth}
                dateLabel={longMonth}
                tooltip={<HistoryTooltip currentMonth={currentMonth} />}
              />
            </figure>
            <div className="mt-2 flex flex-wrap items-center justify-center gap-x-5 gap-y-2 vestry-type-small text-muted-foreground">
              {averageSpent != null && (
                <span className="inline-flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="w-4 border-t border-dashed border-muted-foreground"
                  />
                  Average completed-month spend{' '}
                  <MoneyParts amount={averageSpent} currency={currency} />
                </span>
              )}
              <span className="inline-flex items-center gap-2">
                <span aria-hidden="true" className="size-2 rounded-sm bg-muted-foreground/15" />
                Projected spending
              </span>
            </div>
          </>
        )}
      </MetricCard>
    </section>
  )
}
