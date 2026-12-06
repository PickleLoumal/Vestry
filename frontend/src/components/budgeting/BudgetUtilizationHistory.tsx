import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { useSpendingForecast } from '@/shared/api/budgetPlan'
import type { SpendingForecastPoint } from '@/shared/api/generated/model'
import { type ReactNode, useLayoutEffect } from 'react'
import { useBudgetPanelLayout } from './BudgetOverviewPanels'
import { BudgetSpendingChart } from './BudgetSpendingChart'
import './budget-forecast-progress.css'
import './budget-pace-ruler.css'

const monthFormatter = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' })
const shortMonth = (month: string) => monthFormatter.format(new Date(`${month}-01T00:00:00Z`))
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
  return <BudgetUtilizationHistory categoryId={categoryId} embedded />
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
  currency,
}: {
  currency: string
  active?: boolean
  payload?: readonly { payload?: SpendingForecastPoint }[]
  currentMonth: string
}) {
  const row = payload?.[0]?.payload
  if (!active || !row) return null
  const future = row.month > currentMonth
  const current = row.month === currentMonth
  const currentColor =
    'linear-gradient(var(--today-bar-top), var(--today-bar-middle), var(--today-bar-bottom))'
  return (
    <div className="min-w-44 rounded-lg border border-border-soft bg-background px-3 py-2 text-xs shadow-sm">
      <p className="mb-2 font-medium">
        {longMonth(row.month)}
        {row.month === currentMonth ? ' · MTD' : ''}
      </p>
      {row.actual_spend != null && (
        <p className="flex justify-between gap-5">
          <HistoryLegendLabel color={current ? currentColor : 'var(--pace-activity-total)'}>
            Spent
          </HistoryLegendLabel>
          <MoneyParts amount={row.actual_spend} currency={currency} />
        </p>
      )}
      {!future &&
        row.month !== currentMonth &&
        row.comparable_spend != null &&
        row.comparable_as_of_date && (
          <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
            <HistoryLegendLabel color="linear-gradient(var(--pace-activity-comparison-top), var(--pace-activity-comparison-bottom))">
              By {shortMonth(row.month)} {Number(row.comparable_as_of_date.slice(-2))}
            </HistoryLegendLabel>
            <MoneyParts amount={row.comparable_spend} currency={currency} />
          </p>
        )}
      {row.forecast_total_spend != null ? (
        <p className="mt-1 flex justify-between gap-5 text-muted-foreground">
          <HistoryLegendLabel
            color={current ? currentColor : 'var(--muted-foreground)'}
            opacity={current ? 0.22 : 0.12}
          >
            {future ? 'Projected' : 'Projected month end'}
          </HistoryLegendLabel>
          <MoneyParts amount={row.forecast_total_spend} currency={currency} />
        </p>
      ) : future || row.month === currentMonth ? (
        <p className="mt-1 text-muted-foreground">Projection unavailable</p>
      ) : null}
      {!future && row.actual_spend == null && (
        <p className="text-muted-foreground">Spending unavailable</p>
      )}
    </div>
  )
}

export function BudgetUtilizationHistory({
  onSelectMonth,
  className,
  categoryId,
  embedded = false,
}: {
  selectedMonth?: string
  onSelectMonth?: (month: string) => void
  className?: string
  categoryId?: string
  embedded?: boolean
}) {
  const panelLayout = useBudgetPanelLayout()
  const query = useSpendingForecast()
  const data = query.data
  const series = data?.series.find((item) =>
    categoryId ? item.scope === 'category' && item.identity === categoryId : item.scope === 'total'
  )
  const rows = series?.points ?? []
  const isLoading = query.isPending
  const isError = query.isError
  const currentMonth = data?.current_month ?? ''
  const currency = data?.currency ?? ''
  const averageSpent = series?.average_spend ?? null
  const currentSpent = series?.current_spend ?? null
  const dayOfMonth = data?.as_of_date.slice(-2) ?? ''
  useLayoutEffect(() => {
    if (!embedded) panelLayout?.invalidateLayout()
  }, [embedded, isLoading, isError, data, panelLayout?.invalidateLayout])

  return (
    <HistorySurface
      embedded={embedded}
      className={className}
      range={
        rows.length ? `${longMonth(rows[0].month)} – ${longMonth(rows[rows.length - 1].month)}` : ''
      }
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
            <BudgetSpendingChart
              data={rows}
              today={currentMonth}
              pace={averageSpent}
              dateFormatter={shortMonth}
              onSelectDate={onSelectMonth}
              dateLabel={longMonth}
              tooltip={<HistoryTooltip currentMonth={currentMonth} currency={currency} />}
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
