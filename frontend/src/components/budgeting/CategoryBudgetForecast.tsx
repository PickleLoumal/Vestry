import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { useCategories } from '@/features/categories/hooks'
import { cn } from '@/lib/utils'
import type { BudgetPlanCategoryItem, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { Pen01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useEffect, useMemo, useRef } from 'react'
import { BudgetCategoryStatistics } from './BudgetCategoryStatistics'
import {
  BudgetDayPreview,
  budgetDayAmounts,
  shortBudgetDate,
  useBudgetDayPreview,
} from './BudgetDayPreview'
import { BudgetForecastProgressChart } from './BudgetForecastProgressChart'
import { BudgetPeriodTransactions } from './BudgetPeriodTransactions'
import { BudgetSubcategories } from './BudgetSubcategories'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'
import { type CategoryForecast, budgetDayDate, categoryForecast } from './categoryForecast'
import { useBudgetCategorySelection } from './useBudgetCategorySelection'
import './category-budget-forecast.css'

function outcome(plan: BudgetPlanResponse, forecast: CategoryForecast) {
  if (!forecast.hasBudget) return 'No allocation'
  if (forecast.state === 'future') return 'Not started'
  if (forecast.state === 'past') return `${Math.round(forecast.utilization ?? 0)}% used`
  if (forecast.exhausted) return 'Budget reached'
  if (forecast.exhaustionDay != null) {
    return `Runs out ${shortBudgetDate(forecast.exhaustionDate ?? plan.period_end)}`
  }
  if (forecast.projectedPct != null) return `~${Math.round(forecast.projectedPct)}% at month end`
  return 'Forecast pending'
}

function Timeline({
  category,
  forecast,
  plan,
}: {
  plan: BudgetPlanResponse
  category: BudgetPlanCategoryItem
  forecast: CategoryForecast
}) {
  const hover = useBudgetDayPreview()
  return (
    <>
      <div
        className="category-forecast-timeline"
        data-hovering={hover.preview != null || undefined}
        onPointerLeave={hover.close}
      >
        {Array.from({ length: forecast.days }, (_, index) => {
          const day = index + 1
          const actual = forecast.actual[index]?.cumulative
          const estimate =
            day <= forecast.observed
              ? actual
              : forecast.projectedSeries[day - forecast.observed - 1]
          const ratio =
            forecast.hasBudget && estimate != null ? estimate / category.allocated_amount : null
          const over = ratio != null && ratio >= 1
          return (
            <span
              key={day}
              data-active={hover.preview?.day === day || undefined}
              aria-describedby={hover.open && hover.preview?.day === day ? hover.id : undefined}
              onPointerEnter={(event) => {
                if (event.pointerType !== 'touch') hover.hover(day, event.currentTarget)
              }}
              data-day={day}
              className={cn(
                'category-forecast-cell',
                ratio == null && 'is-empty',
                over && day > forecast.observed && 'is-over',
                day <= forecast.observed && over && 'is-spent-over'
              )}
              style={
                ratio != null && !over
                  ? {
                      backgroundColor: `color-mix(in srgb, var(--budget-timeline-blue) ${25 + Math.min(1, Math.max(0, ratio)) * 65}%, transparent)`,
                    }
                  : undefined
              }
            />
          )
        })}
        {forecast.state === 'current' && (
          <span
            className="category-forecast-now"
            style={{ left: `${(forecast.observed / forecast.days) * 100}%` }}
          />
        )}
        {forecast.exhaustionDay != null && (
          <span
            className="category-forecast-exhaustion"
            style={{ left: `${(forecast.exhaustionDay / forecast.days) * 100}%` }}
          />
        )}
      </div>
      <BudgetDayPreview hover={hover} plan={plan} forecast={forecast} />
    </>
  )
}

function DailySpending({
  plan,
  forecast,
}: { plan: BudgetPlanResponse; forecast: CategoryForecast }) {
  const hover = useBudgetDayPreview()
  if (!forecast.actual.length) return null
  const points = Array.from({ length: forecast.days }, (_, i) => ({
    day: i + 1,
    ...budgetDayAmounts(forecast, i + 1),
  }))
  const max = Math.max(
    forecast.evenDaily ?? 0,
    ...points.map((point) => Math.abs(point.daily ?? 0)),
    1
  )
  const today = forecast.actual.at(-1)
  return (
    <div className="budget-daily-spending mt-5 border-t border-border/50 pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-sm">
        <span className="text-foreground">Daily spending</span>
        {forecast.state === 'current' && today && (
          <span className="text-xs text-muted-foreground">
            Today, <MoneyParts amount={today.amount} currency={plan.currency} /> so far
          </span>
        )}
      </div>
      <div
        className="budget-daily-plot"
        onPointerLeave={hover.close}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) hover.close()
        }}
        data-hovering={hover.preview != null || undefined}
      >
        {forecast.evenDaily != null && (
          <div
            className="budget-daily-even"
            style={{ bottom: `${(forecast.evenDaily / max) * 100}%` }}
          />
        )}
        {points.map((point) => (
          <button
            type="button"
            key={point.day}
            data-day={point.day}
            className="budget-daily-hit"
            data-active={hover.preview?.day === point.day || undefined}
            aria-label={`${shortBudgetDate(budgetDayDate(plan, point.day))}, ${point.projected ? 'projected' : 'actual'} spending`}
            aria-describedby={hover.open && hover.preview?.day === point.day ? hover.id : undefined}
            onPointerEnter={(event) => {
              if (event.pointerType !== 'touch') hover.hover(point.day, event.currentTarget)
            }}
            onFocus={(event) => {
              if (event.currentTarget.matches(':focus-visible'))
                hover.focus(point.day, event.currentTarget)
            }}
            onClick={(event) => hover.focus(point.day, event.currentTarget)}
          >
            <span
              className="budget-daily-bar"
              data-projected={point.projected || undefined}
              data-unavailable={point.daily == null || undefined}
              data-refund={(point.daily != null && point.daily < 0) || undefined}
              style={{
                height:
                  point.daily == null
                    ? '2px'
                    : `${Math.max(0.7, (Math.abs(point.daily) / max) * 100)}%`,
              }}
            />
          </button>
        ))}
      </div>
      <div className="mt-2 flex items-start justify-between gap-2 text-xs text-muted-foreground">
        <span className="shrink-0">{shortBudgetDate(plan.period_start)}</span>
        <span className="text-center">
          <span aria-hidden="true">┄</span> Even pace,{' '}
          {forecast.evenDaily == null ? (
            '—'
          ) : (
            <MoneyParts amount={forecast.evenDaily} currency={plan.currency} />
          )}{' '}
          a day
        </span>
        <span className="shrink-0">{shortBudgetDate(plan.period_end)}</span>
      </div>
      <BudgetDayPreview hover={hover} plan={plan} forecast={forecast} />
    </div>
  )
}

function ForecastCard({ enabled, children }: { enabled: boolean; children: ReactNode }) {
  return enabled ? (
    <MetricCard className={OVERVIEW_OUTER_CARD_SHADOW_CLASS} contentClassName="p-0">
      {children}
    </MetricCard>
  ) : (
    <>{children}</>
  )
}

export function CategoryBudgetForecast({
  plan,
  onEditCategory,
  focusedCategoryId,
}: {
  plan: BudgetPlanResponse
  focusedCategoryId?: string
  onEditCategory?: (category: BudgetPlanCategoryItem) => void
}) {
  const { data: categoryData } = useCategories()
  const categoriesById = useMemo(
    () => new Map((categoryData?.items ?? []).map((category) => [category.id, category])),
    [categoryData]
  )
  const categoryMarker = (category: BudgetPlanCategoryItem) => {
    const record = categoriesById.get(category.category_id)
    return (
      <CategoryTreeMarker
        color={record?.color || defaultColorForName(category.category_name)}
        group={record ? !record.is_leaf : true}
      />
    )
  }
  const queryClient = useQueryClient()
  const warmup = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const cancelWarmup = () => clearTimeout(warmup.current)
  useEffect(() => () => clearTimeout(warmup.current), [plan.period_start, plan.as_of_date])
  const prefetch = (categoryId: string) => {
    cancelWarmup()
    warmup.current = setTimeout(() => {
      const options = budgetPeriodTransactionsQuery(plan, categoryId)
      if (options.enabled) void queryClient.prefetchInfiniteQuery(options)
    }, 120)
  }
  const { selectedId, pendingId, select } = useBudgetCategorySelection(plan)
  const selected = focusedCategoryId
    ? plan.categories.find((category) => category.category_id === focusedCategoryId)
    : (plan.categories.find((category) => category.category_id === selectedId) ??
      plan.categories[0])
  const forecast = selected ? categoryForecast(plan, selected) : null
  return (
    <section aria-labelledby="category-forecast-heading">
      <div
        className={
          focusedCategoryId ? 'sr-only' : 'mb-3 flex flex-wrap items-baseline justify-between gap-2'
        }
      >
        <OverviewSectionTitle
          id="category-forecast-heading"
          className={focusedCategoryId ? 'sr-only' : 'mb-0'}
        >
          Category forecast
        </OverviewSectionTitle>
        {!focusedCategoryId && (
          <span className="text-xs text-muted-foreground">
            {shortBudgetDate(plan.period_start)} – {shortBudgetDate(plan.period_end)}
          </span>
        )}
      </div>
      <div className={focusedCategoryId ? 'budget-notification-detail-container' : undefined}>
        <div className={focusedCategoryId ? 'budget-notification-detail-layout' : undefined}>
          <div className="min-w-0">
            <ForecastCard enabled={!focusedCategoryId}>
              {!selected || !forecast ? (
                <p className="p-8 text-center text-sm text-muted-foreground">
                  No budgetable categories to track.
                </p>
              ) : (
                <div
                  className={cn(
                    'category-forecast-layout',
                    focusedCategoryId && 'category-forecast-focused'
                  )}
                >
                  <ForecastCard enabled={Boolean(focusedCategoryId)}>
                    <div className="min-w-0 p-5">
                      <div className="overflow-x-auto">
                        <div className="min-w-[480px]">
                          <div className="category-forecast-row vestry-type-detail mb-1 text-muted-foreground">
                            {!focusedCategoryId && <span>Category</span>}
                            <div className="relative flex justify-between">
                              <span>{shortBudgetDate(plan.period_start)}</span>
                              <span
                                className="absolute top-0 -translate-x-1/2 whitespace-nowrap"
                                style={{ left: forecast.state === 'current' ? `${(forecast.observed / forecast.days) * 100}%` : '50%' }}
                              >
                                {forecast.state === 'current'
                                  ? `Today · ${shortBudgetDate(plan.as_of_date)}`
                                  : forecast.state === 'past'
                                    ? 'Completed'
                                    : 'Upcoming'}
                              </span>
                              <span>{shortBudgetDate(plan.period_end)}</span>
                            </div>
                            <span>At current pace</span>
                          </div>
                          {plan.categories
                            .filter(
                              (category) =>
                                !focusedCategoryId || category.category_id === focusedCategoryId
                            )
                            .map((category) => {
                              const row = categoryForecast(plan, category)
                              const active = category.category_id === selected.category_id
                              return (
                                <button
                                  type="button"
                                  key={category.category_id}
                                  aria-label={
                                    focusedCategoryId
                                      ? `${category.category_name} budget progress`
                                      : undefined
                                  }
                                  aria-pressed={active}
                                  aria-busy={pendingId === category.category_id}
                                  aria-controls="category-forecast-detail"
                                  onPointerEnter={(event) => {
                                    if (event.pointerType !== 'touch')
                                      prefetch(category.category_id)
                                  }}
                                  onPointerLeave={cancelWarmup}
                                  onFocus={() => prefetch(category.category_id)}
                                  onBlur={cancelWarmup}
                                  onClick={() => {
                                    cancelWarmup()
                                    select(category.category_id)
                                  }}
                                  className={cn(
                                    'category-forecast-row category-forecast-button',
                                    active && !focusedCategoryId && 'is-selected'
                                  )}
                                >
                                  {!focusedCategoryId && (
                                    <span
                                      className="flex min-w-0 items-center gap-2 text-sm"
                                      title={category.category_name}
                                    >
                                      {categoryMarker(category)}
                                      <span className="truncate">{category.category_name}</span>
                                    </span>
                                  )}
                                  <Timeline category={category} forecast={row} plan={plan} />
                                  <span className="min-w-0 text-sm">
                                    <span
                                      className={cn(
                                        'block truncate',
                                        row.exhaustionDay != null
                                          ? 'text-rose-ink'
                                          : 'text-foreground'
                                      )}
                                    >
                                      {outcome(plan, row)}
                                    </span>
                                    <span className="mt-1 block text-xs text-muted-foreground">
                                      {row.hasBudget
                                        ? `${Math.round(row.utilization ?? category.utilization_pct)}% used`
                                        : 'Set a category budget'}
                                    </span>
                                  </span>
                                </button>
                              )
                            })}
                        </div>
                      </div>
                      {!focusedCategoryId && (
                        <>
                          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[10px] text-muted-foreground">
                            <span className="flex items-center gap-1.5">
                              Projected use{' '}
                              <i className="h-2 w-2 rounded-sm bg-[color-mix(in_srgb,var(--budget-timeline-blue)_25%,transparent)]" />
                              <i className="h-2 w-2 rounded-sm bg-[color-mix(in_srgb,var(--budget-timeline-blue)_58%,transparent)]" />
                              <i className="h-2 w-2 rounded-sm bg-[color-mix(in_srgb,var(--budget-timeline-blue)_90%,transparent)]" />
                            </span>
                            <span className="flex items-center gap-1.5">
                              <i className="category-forecast-cell is-over h-2 w-3" />
                              Over budget
                            </span>
                            {forecast.state === 'current' && <span>│ Today</span>}
                            <span className="text-rose-ink">● Budget reached</span>
                          </div>
                          <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                            Assumes your average daily spend continues. Select a category for
                            details.
                          </p>
                        </>
                      )}
                    </div>
                  </ForecastCard>
                  <ForecastCard enabled={Boolean(focusedCategoryId)}>
                    <section
                      id="category-forecast-detail"
                      className="category-forecast-detail min-w-0 p-5"
                      aria-label={`${selected.category_name} forecast details`}
                      aria-busy={pendingId !== null}
                    >
                      {!focusedCategoryId && (
                        <h3 className="flex items-center gap-2 text-sm font-medium">
                          {categoryMarker(selected)}
                          {selected.category_name}
                        </h3>
                      )}
                      <div
                        className={cn('mb-6 flex items-center gap-3', !focusedCategoryId && 'mt-3')}
                      >
                        <p
                          className={cn(
                            'vestry-type-money min-w-0 flex flex-1 flex-wrap items-baseline gap-x-2 gap-y-1 text-foreground',
                            OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
                          )}
                        >
                          <MoneyParts amount={selected.spent} currency={plan.currency} />
                          <span className="text-muted-foreground">
                            /{' '}
                            <MoneyParts
                              amount={selected.allocated_amount}
                              currency={plan.currency}
                            />
                          </span>
                        </p>
                        {onEditCategory && (
                          <button
                            type="button"
                            className="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                            aria-label={`Edit budget for ${selected.category_name}`}
                            onClick={() => onEditCategory(selected)}
                          >
                            <HugeiconsIcon
                              icon={Pen01Icon}
                              size={16}
                              strokeWidth={1.7}
                              aria-hidden
                            />
                          </button>
                        )}
                      </div>
                      <BudgetForecastProgressChart
                        plan={plan}
                        category={selected}
                        forecast={forecast}
                        summary={outcome(plan, forecast)}
                      />
                      <DailySpending plan={plan} forecast={forecast} />
                      <p className="mt-4 text-[10px] leading-relaxed text-muted-foreground">
                        Based on saved allocations. Forecasts use completed days this month; today’s
                        spend is included in the total.
                      </p>
                      {!focusedCategoryId && (
                        <BudgetPeriodTransactions plan={plan} categoryId={selected.category_id} />
                      )}
                      <BudgetSubcategories
                        category={selected}
                        currency={plan.currency}
                        categoriesById={categoriesById}
                      />
                      {!focusedCategoryId && (
                        <BudgetCategoryStatistics category={selected} currency={plan.currency} />
                      )}
                    </section>
                  </ForecastCard>
                </div>
              )}
            </ForecastCard>
            {focusedCategoryId && selected && (
              <BudgetPeriodTransactions
                plan={plan}
                categoryId={selected.category_id}
                variant="activity"
              />
            )}
          </div>
          {focusedCategoryId && selected?.allocation_stats && (
            <aside
              className="budget-notification-statistics min-w-0"
              aria-label="Budget statistics"
            >
              <BudgetCategoryStatistics
                category={selected}
                currency={plan.currency}
                className="mt-0"
              />
            </aside>
          )}
        </div>
      </div>
    </section>
  )
}
