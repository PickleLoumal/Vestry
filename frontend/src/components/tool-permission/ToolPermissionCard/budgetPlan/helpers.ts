import { formatCellValue } from '../shared/formatters'

export const formatBudgetPlanDelta = (delta: number | null, currency: string): string => {
  if (delta === null || Math.abs(delta) < 0.005) return '—'
  const sign = delta > 0 ? '+' : '-'
  return `${sign}${formatCellValue('amount', Math.abs(delta))} ${currency}`
}
