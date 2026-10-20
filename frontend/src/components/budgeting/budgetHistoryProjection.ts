import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { BudgetUtilizationMonthPoint } from './useBudgetUtilizationHistory'

export function shiftBudgetMonth(month: string, offset: number): string {
  const [year, monthNumber] = month.split('-').map(Number)
  return new Date(Date.UTC(year, monthNumber - 1 + offset, 1)).toISOString().slice(0, 7)
}

export type BudgetSpendingRow = {
  date: string
  actual: number | null
  projected: number | null
  comparable?: number | null
  currency: string | null
  point?: BudgetUtilizationMonthPoint
}

/** Future months use a six-completed-month median estimate, never a saved budget or actual. */
export function buildBudgetSpendingProjection(
  currentMonth: string,
  points: BudgetUtilizationMonthPoint[],
  currentPlan: BudgetPlanResponse | null,
  medianSpent: number | null,
  categoryId?: string
): BudgetSpendingRow[] {
  const byMonth = new Map(points.map((point) => [point.month, point]))
  const currency =
    points.find((point) => point.currency != null)?.currency ?? currentPlan?.currency ?? null
  return Array.from({ length: 12 }, (_, index) => {
    const date = shiftBudgetMonth(currentMonth, index - 6)
    const point = byMonth.get(date)
    if (date > currentMonth) return { date, actual: null, projected: medianSpent, currency }
    const actual = point?.availability === 'available' ? point.spent : null
    // Only combine the same month's, same-currency canonical pace and actuals.
    const estimate =
      date === currentMonth &&
      currentPlan?.month.slice(0, 7) === currentMonth &&
      currentPlan.currency === point?.currency
        ? categoryId
          ? (currentPlan.categories.find((category) => category.category_id === categoryId)
              ?.forecast?.projected_month_end_amount ?? null)
          : currentPlan.pace.projected_month_end_amount
        : null
    return {
      date,
      actual,
      comparable: date < currentMonth ? (point?.comparableSpent ?? null) : null,
      point,
      currency: point?.currency ?? currency,
      projected: actual != null && estimate != null ? Math.max(0, estimate - actual) : null,
    }
  })
}
