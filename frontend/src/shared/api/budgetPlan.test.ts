import { beforeEach, describe, expect, it, vi } from 'vitest'

const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('./fetcher', () => ({ customFetch: fetchMocks.customFetch }))

import {
  getBudgetHistory,
  getBudgetHistoryQueryKey,
  getBudgetPlan,
  getBudgetPlanQueryKey,
} from './budgetPlan'

beforeEach(() => fetchMocks.customFetch.mockReset())

describe('getBudgetPlanQueryKey', () => {
  it('includes as-of date and null assume_total by default', () => {
    expect(getBudgetPlanQueryKey('2026-07', '2026-07-04')).toEqual([
      '/budgets/plan',
      '2026-07',
      '2026-07-04',
      null,
    ])
  })

  it('can include an assumed total for history reads', () => {
    expect(getBudgetPlanQueryKey('2026-07', '2026-07-04', 20_000)).toEqual([
      '/budgets/plan',
      '2026-07',
      '2026-07-04',
      20_000,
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

  it('sends assume_total when requested', async () => {
    fetchMocks.customFetch.mockResolvedValue({})

    await getBudgetPlan('2026-05', '2026-05-31', { assumeTotal: 20_000 })

    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan?month=2026-05&as_of_date=2026-05-31&assume_total=20000',
      expect.objectContaining({ method: 'GET' })
    )
  })
})

describe('budget history', () => {
  it('keys the full month range and assumption as one query', () => {
    expect(getBudgetHistoryQueryKey('2026-03', '2026-08', '2026-08-15', 20_000)).toEqual([
      '/budgets/plan/history',
      '2026-03',
      '2026-08',
      '2026-08-15',
      20_000,
    ])
  })

  it('requests all monthly points in one history call', async () => {
    fetchMocks.customFetch.mockResolvedValue({ points: [] })

    await getBudgetHistory('2026-03', '2026-08', '2026-08-15', { assumeTotal: 20_000 })

    expect(fetchMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan/history?start_month=2026-03-01&end_month=2026-08-01&as_of_date=2026-08-15&assume_total=20000',
      expect.objectContaining({ method: 'GET' })
    )
  })
})
