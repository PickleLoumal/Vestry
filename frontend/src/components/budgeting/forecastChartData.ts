import type { BudgetForecast, BudgetPlanResponse } from '@/shared/api/budgetPlan'

export function budgetDayDate(plan: Pick<BudgetPlanResponse, 'period_start'>, day: number): string {
  const date = new Date(`${plan.period_start}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + day - 1)
  return date.toISOString().slice(0, 10)
}

/** Rendering coordinates only. Financial values and decisions are supplied by the server. */
export function forecastChartData(forecast: BudgetForecast) {
  return {
    state: forecast.period_state,
    days: forecast.period_day_count,
    observed: forecast.observed_day_count,
    actual: forecast.daily_points.flatMap((point) =>
      point.actual_spend != null && point.actual_cumulative_spend != null
        ? [
            {
              day: point.day,
              amount: point.actual_spend,
              cumulative: point.actual_cumulative_spend,
            },
          ]
        : []
    ),
    dailyPoints: forecast.daily_points,
    projected: forecast.projected_month_end_amount,
    projectedPoints: forecast.daily_points.flatMap((point) =>
      point.forecast_cumulative_spend != null
        ? [{ day: point.day, amount: point.forecast_cumulative_spend }]
        : []
    ),
    hasBudget: forecast.has_budget,
    exhausted: forecast.budget_exhausted,
    exhaustionDay: forecast.exhaustion_day,
    exhaustionDate: forecast.exhaustion_date,
    utilization: forecast.actual_pct,
    projectedPct: forecast.projected_utilization_pct,
    rate: forecast.daily_rate,
    evenDaily: forecast.even_daily_amount,
    paceRatio: forecast.pace_ratio,
    remainingDaily: forecast.remaining_daily_amount,
    pending: forecast.pending_amount,
    committed: forecast.committed_amount,
  }
}
export type ForecastChartData = ReturnType<typeof forecastChartData>
