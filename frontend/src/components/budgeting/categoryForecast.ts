import type { BudgetPlanCategoryItem, BudgetPlanResponse } from '@/shared/api/budgetPlan'

export function budgetDayDate(plan: Pick<BudgetPlanResponse, 'period_start'>, day: number): string {
  const date = new Date(`${plan.period_start}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + day - 1)
  return date.toISOString().slice(0, 10)
}

/** Adapt the server's forecast for chart coordinates; do not recompute financial estimates. */
export function categoryForecast(plan: BudgetPlanResponse, category: BudgetPlanCategoryItem) {
  const forecast = category.forecast
  const state =
    forecast?.period_state ??
    (plan.as_of_date < plan.period_start
      ? 'future'
      : plan.as_of_date > plan.period_end
        ? 'past'
        : 'current')
  const daily = forecast?.daily_spend ?? null
  const cumulative = forecast?.cumulative_spend
  const actual =
    daily && cumulative?.length === daily.length
      ? daily.map((amount, index) => ({ day: index + 1, amount, cumulative: cumulative[index] }))
      : []
  return {
    pending: forecast?.commitments_available ? (forecast.pending_amount ?? null) : null,
    committed: forecast?.commitments_available ? (forecast.committed_amount ?? null) : null,
    days: plan.period_day_count,
    state,
    observed: forecast?.observed_day_count ?? 0,
    daily,
    rate: forecast?.daily_rate ?? null,
    projected: forecast?.projected_month_end_amount ?? null,
    projectedSeries: forecast?.projected_cumulative_spend ?? [],
    hasBudget: category.allocated_amount > 0,
    exhausted: forecast?.status === 'budget_reached',
    exhaustionDay: forecast?.exhaustion_day ?? null,
    exhaustionDate: forecast?.exhaustion_date ?? null,
    actual,
    evenDaily: forecast?.even_daily_amount ?? null,
    paceRatio: forecast?.pace_ratio ?? null,
    remainingDaily: forecast?.remaining_daily_amount ?? null,
    utilization: forecast?.utilization_pct ?? null,
    projectedPct: forecast?.projected_utilization_pct ?? null,
  }
}

export type CategoryForecast = ReturnType<typeof categoryForecast>
