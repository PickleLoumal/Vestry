import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'

/** Adapt canonical total-plan amounts, including expenses outside category allocations. */
export function totalBudgetProgress(plan: BudgetPlanResponse) {
  const progress = plan.progress
  const daily = progress?.daily_spend
  const cumulative = progress?.cumulative_spend
  return {
    days: plan.period_day_count,
    state:
      plan.as_of_date < plan.period_start
        ? ('future' as const)
        : plan.as_of_date > plan.period_end
          ? ('past' as const)
          : ('current' as const),
    observed: progress?.observed_day_count ?? 0,
    actual:
      daily && cumulative?.length === daily.length
        ? daily.map((amount, index) => ({ day: index + 1, amount, cumulative: cumulative[index] }))
        : [],
    projected: plan.pace.projected_month_end_amount,
    projectedSeries: progress?.projected_cumulative_spend ?? [],
    hasBudget: plan.total_amount > 0,
    exhausted: plan.total_amount > 0 && plan.spent >= plan.total_amount,
    exhaustionDay: progress?.exhaustion_day ?? null,
    exhaustionDate: progress?.exhaustion_date ?? null,
    utilization: plan.utilization_pct,
  }
}
