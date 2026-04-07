/** Calendar month key in local timezone: YYYY-MM */
export function getCurrentBudgetMonthValue(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
