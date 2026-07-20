import { getLocalDateKey, getLocalMonthKey } from '@/hooks/useLocalDateKey'
/** Calendar month key in local timezone: YYYY-MM */
export function getCurrentBudgetMonthValue(timeZone: string, date = new Date()): string {
  return getLocalMonthKey(date, timeZone)
}

/** Query params for GET /budgets/comparison — mirrors BudgetingPage's month-derived comparison behavior. */
export function getExpenseKpiBudgetComparisonParams(
  window: 'month' | 'quarter' | 'year',
  timeZone: string,
  date = new Date()
): {
  period_type: 'month' | 'quarter' | 'year'
  period_value: string
  template_period_value?: string
} {
  const currentMonth = getCurrentBudgetMonthValue(timeZone, date)
  const [y, m] = currentMonth.split('-').map(Number)
  if (window === 'month') {
    return { period_type: 'month', period_value: currentMonth }
  }
  if (window === 'year') {
    return {
      period_type: 'year',
      period_value: String(y),
      template_period_value: currentMonth,
    }
  }
  const q = Math.floor((m - 1) / 3) + 1
  return {
    period_type: 'quarter',
    period_value: `${y}-Q${q}`,
    template_period_value: currentMonth,
  }
}

/** Local calendar date YYYY-MM-DD (matches transaction summary / chat summary helpers). */
export function getLocalIsoDate(date: Date, timeZone: string): string {
  return getLocalDateKey(date, timeZone)
}
