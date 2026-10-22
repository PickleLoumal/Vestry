import { useBudgetUtilizationHistory } from '@/components/budgeting/useBudgetUtilizationHistory'
import { DailyPaceChart } from '@/components/charts/daily-pace-chart'
import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { type ReactNode, useLayoutEffect } from 'react'
import { useBudgetPanelLayout } from './BudgetOverviewPanels'
import './budget-forecast-progress.css'
import './budget-pace-ruler.css'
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
const SUMMARY_MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
} as const

function HistorySurface({
  embedded,
  range,
  className,
  children,
}: {
  embedded: boolean
  range: string
  className?: string
  children: ReactNode
}) {
  if (embedded)
    return (
      <section
        data-slot="budget-history"
        className={cn(
          'pace-activity-palette mt-5 min-w-0 border-t border-border/50 pt-4',
          className
        )}
        aria-label="Monthly spending"
      >
        <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
          <h4 className="text-sm text-foreground">Monthly spending</h4>
          <span className="text-[11px] text-muted-foreground">{range}</span>
        </div>
        {children}
      </section>
    )
  return (
    <section
      data-slot="budget-history"
      className={cn('flex min-w-0 flex-col', className)}
      aria-labelledby="budgeting-history-heading"
    >
      <div
        data-budget-panel-static
        className="mb-3 flex flex-wrap items-center justify-between gap-3"
      >
        <OverviewSectionTitle id="budgeting-history-heading" className="mb-0">
          Spending trend
        </OverviewSectionTitle>
        <span className="vestry-type-small text-muted-foreground">{range}</span>
      </div>
      <MetricCard
        padding="md"
        className={cn(
          'pace-activity-palette relative flex w-full flex-1 flex-col',
          OVERVIEW_OUTER_CARD_SHADOW_CLASS
        )}
        contentClassName="flex min-h-0 flex-1 flex-col p-5"
      >
        {children}
      </MetricCard>
    </section>
  )
}

export function BudgetMonthlySpending({ categoryId }: { categoryId: string }) {
  const timezone = useProfileTimezone()
  return <BudgetUtilizationHistory timezone={timezone} categoryId={categoryId} embedded />
}

function HistoryLegendLabel({
  children,
  color,
  opacity = 1,
}: {
  children: ReactNode
  color?: string
  opacity?: number
}) {
  return (
    <span className="inline-flex items-center gap-2 text-muted-foreground">
      <span
        aria-hidden="true"
        className={cn('size-2 shrink-0 rounded-sm', !color && 'border border-border-strong')}
        style={{ background: color, opacity }}
      />
      {children}
    </span>
  )
}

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
  const current = row.date === currentMonth
  const currentColor =
    'linear-gradient(var(--today-bar-top), var(--today-bar-middle), var(--today-bar-bottom))'
  return (
    <div className="min-w-44 rounded-lg border border-border-soft bg-background px-3 py-2 text-xs shadow-sm">
      <p className="mb-2 font-medium">
        {longMonth(row.date)}
        {row.date === currentMonth ? ' · MTD' : ''}
      </p>
      {row.actual != null && (
        <p className="flex justify-between gap-5">
          <HistoryLegendLabel color={current ? currentColor : 'var(--pace-activity-total)'}>
            Spent
          </HistoryLegendLabel>
          <MoneyParts amount={row.actual} currency={row.currency} />
        </p>
      )}
      {!future &&
        row.date !== currentMonth &&
        row.comparable != null &&
        row.point?.comparableAsOfDate && (
          <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
            <HistoryLegendLabel color="linear-gradient(var(--pace-activity-comparison-top), var(--pace-activity-comparison-bottom))">
              By {shortMonth(row.date)} {Number(row.point.comparableAsOfDate.slice(-2))}
            </HistoryLegendLabel>
            <MoneyParts amount={row.comparable} currency={row.currency} />
          </p>
        )}
      {row.projected != null ? (
        <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
          <HistoryLegendLabel
            color={current ? currentColor : 'var(--muted-foreground)'}
            opacity={current ? 0.22 : 0.12}
          >
            {future ? 'Projected' : 'Projected month end'}
          </HistoryLegendLabel>
          <MoneyParts amount={(row.actual ?? 0) + row.projected} currency={row.currency} />
        </p>
      ) : future || row.date === currentMonth ? (
        <p className="mt-1 text-muted-foreground">Projection unavailable</p>
      ) : null}
      {!future && row.actual == null && (
        <p className="text-muted-foreground">Spending unavailable</p>
      )}
      {row.point?.totalAmount != null && (
        <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
          <HistoryLegendLabel>
            {row.point.budgetAssumed ? 'Assumed budget' : 'Budget'}
          </HistoryLegendLabel>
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
  categoryId,
  embedded = false,
}: {
  timezone: string
  selectedMonth?: string
  onSelectMonth?: (month: string) => void
  className?: string
  categoryId?: string
  embedded?: boolean
}) {
  const today = useLocalDateKey(timezone)
  const panelLayout = useBudgetPanelLayout()
  const currentMonth = today.slice(0, 7)
  const { points, isLoading, isError, averageSpent, medianSpent } = useBudgetUtilizationHistory({
    timezone,
    startDate: `${shiftBudgetMonth(currentMonth, -6)}-01`,
    endDate: today,
    categoryId,
  })
  // Shares the page's query cache, and remains anchored to today when another month is selected.
  const currentPlanQuery = useBudgetPlan(currentMonth, { asOfDate: today })
  const currentPlan =
    !currentPlanQuery.isError && currentPlanQuery.data?.availability === 'available'
      ? currentPlanQuery.data
      : null
  useLayoutEffect(() => {
    if (!embedded) panelLayout?.invalidateLayout()
  }, [embedded, isLoading, isError, points, currentPlan, panelLayout?.invalidateLayout])
  const rows = buildBudgetSpendingProjection(
    currentMonth,
    points,
    currentPlan,
    medianSpent,
    categoryId
  )
  const currency = rows.find((row) => row.currency != null)?.currency ?? null
  const currentSpent = rows.find((row) => row.date === currentMonth)?.actual ?? null
  const dayOfMonth = Number(today.slice(-2))

  return (
    <HistorySurface
      embedded={embedded}
      className={className}
      range={`${longMonth(rows[0].date)} – ${longMonth(rows[11].date)}`}
    >
      {isLoading ? (
        <Skeleton className="h-72 w-full rounded-lg" />
      ) : isError ? (
        <p className="text-sm text-muted-foreground">Could not load budget history.</p>
      ) : (
        <>
          <dl
            data-budget-panel-static
            className={cn(
              'budget-progress-legend budget-pace-legend min-w-0 shrink-0 text-muted-foreground',
              OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
            )}
          >
            {[
              {
                label: 'Average',
                amount: averageSpent,
                color: 'color-mix(in srgb, var(--muted-foreground) 18%, transparent)',
              },
              {
                label: 'MTD',
                amount: currentSpent,
                color: 'var(--pace-activity-blue)',
              },
            ].map(({ label, amount, color }) => (
              <div key={label}>
                <dt>
                  <span
                    className="budget-progress-key shrink-0"
                    style={{ backgroundColor: color }}
                    aria-hidden="true"
                  />
                  {label}
                </dt>
                <dd className="vestry-type-money">
                  {amount == null ? (
                    '—'
                  ) : (
                    <MoneyParts
                      amount={amount}
                      currency={currency}
                      options={SUMMARY_MONEY_OPTIONS}
                    />
                  )}
                </dd>
              </div>
            ))}
          </dl>
          <figure
            className={cn('mt-4 w-full', embedded ? 'h-52' : 'min-h-52 flex-1')}
            aria-label="Monthly spending: previous 6 months, current month and next 5 months"
          >
            <DailyPaceChart
              data={rows}
              actualKey="actual"
              projectedKey="projected"
              comparisonKey="comparable"
              appearance="activity"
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
          <div
            data-budget-panel-static
            className="mt-3 flex shrink-0 flex-wrap items-center gap-x-5 gap-y-2 vestry-type-small text-muted-foreground"
          >
            <span className="inline-flex items-center gap-2">
              <span
                aria-hidden="true"
                className="size-2.5 rounded-full bg-[var(--pace-activity-total)]"
              />
              Full month
            </span>
            <span className="inline-flex items-center gap-2">
              <span
                aria-hidden="true"
                className="size-2.5 rounded-full bg-[var(--pace-activity-comparison-top)]"
              />
              By day {dayOfMonth}
            </span>
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="size-2.5 rounded-full bg-muted-foreground/15" />
              Projection
            </span>
          </div>
        </>
      )}
    </HistorySurface>
  )
}
