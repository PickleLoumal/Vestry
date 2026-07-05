import { describe, expect, it } from 'vitest'
import { getBudgetPlanQueryKey } from './budgetPlan'

describe('getBudgetPlanQueryKey', () => {
  it('keeps the legacy month key when no as-of date is provided', () => {
    expect(getBudgetPlanQueryKey('2026-07')).toEqual(['/budgets/plan', '2026-07'])
  })

  it('can include an as-of date for dynamic daily budget caches', () => {
    expect(getBudgetPlanQueryKey('2026-07', '2026-07-04')).toEqual([
      '/budgets/plan',
      '2026-07',
      '2026-07-04',
    ])
  })
})
