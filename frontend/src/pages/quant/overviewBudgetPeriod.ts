/** Calendar month key in local timezone: YYYY-MM */
export function getCurrentBudgetMonthValue(date = new Date()): string {
  const d = date
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

/** Query params for GET /budgets/comparison — mirrors BudgetingPage's month-derived comparison behavior. */
export function getExpenseKpiBudgetComparisonParams(
  window: 'month' | 'quarter' | 'year',
  date = new Date()
): {
  period_type: 'month' | 'quarter' | 'year'
  period_value: string
  template_period_value?: string
} {
  const d = date
  const y = d.getFullYear()
  const m = d.getMonth() + 1
  const currentMonth = getCurrentBudgetMonthValue(d)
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
export function getLocalIsoDate(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}
