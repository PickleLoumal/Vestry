import { beforeEach, describe, expect, it, vi } from 'vitest'

const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('./fetcher', () => ({ customFetch: fetchMocks.customFetch }))

import { getBudgetPlan, getBudgetPlanQueryKey } from './budgetPlan'

beforeEach(() => fetchMocks.customFetch.mockReset())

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

  it('sends the user-local as-of date to the budget pacing endpoint', async () => {
    fetchMocks.customFetch.mockResolvedValue({})

    await getBudgetPlan('2026-07', '2026-07-04')

    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan?month=2026-07&as_of_date=2026-07-04',
      expect.objectContaining({ method: 'GET' })
    )
  })
})
