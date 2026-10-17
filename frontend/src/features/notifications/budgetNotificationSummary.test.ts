import { expect, it } from 'vitest'
import { budgetNotificationSummary } from './budgetNotificationSummary'

it('shows actual utilization above the alert threshold', () => {
  expect(budgetNotificationSummary('HKD 168.00 spent of 130.00 · 2026-10')).toBe('129% used')
})

it('supports monthly alerts and thousands separators', () => {
  expect(budgetNotificationSummary('HKD 1,800.00 spent of 2,000.00 for 2026-10.')).toBe('90% used')
})

it('preserves unsupported alerts and zero-budget amounts', () => {
  expect(budgetNotificationSummary('Budget nearing limit')).toBe('Budget nearing limit')
  const body = 'HKD 168.00 spent of 0.00 · 2026-10'
  expect(budgetNotificationSummary(body)).toBe(body)
})
