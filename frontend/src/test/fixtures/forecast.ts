import type { BudgetForecast } from '@/shared/api/budgetPlan'
import sample from './budgetForecast.json'

export function forecastFixture(overrides: Partial<BudgetForecast> = {}): BudgetForecast {
  const budget =
    overrides.expected_pct && overrides.expected_amount != null
      ? (overrides.expected_amount / overrides.expected_pct) * 100
      : 310
  return {
    ...sample,
    ...(overrides.actual_pct != null ? { actual_ratio: overrides.actual_pct / 100 } : {}),
    ...(overrides.expected_pct != null ? { expected_ratio: overrides.expected_pct / 100 } : {}),
    ...(overrides.projected_month_end_amount != null
      ? { projected_ratio: overrides.projected_month_end_amount / budget }
      : {}),
    ...overrides,
  } as BudgetForecast
}

/** Explicit server calendar fixture; these arrays are test inputs, never application calculations. */
export function forecastDays(
  actual: number[] | null,
  cumulative: number[] | null,
  future: number[] = []
) {
  const observed = actual?.length ?? 0
  return Array.from({ length: Math.max(31, observed + future.length) }, (_, index) => ({
    day: index + 1,
    date: `2026-10-${String(index + 1).padStart(2, '0')}`,
    actual_spend: actual?.[index] ?? null,
    actual_cumulative_spend: cumulative?.[index] ?? null,
    forecast_spend:
      index >= observed && future[index - observed] != null
        ? future[index - observed] - (future[index - observed - 1] ?? cumulative?.at(-1) ?? 0)
        : null,
    forecast_cumulative_spend: future[index - observed] ?? null,
    utilization_pct: null,
    is_over_budget: false,
  }))
}
