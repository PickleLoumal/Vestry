import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { type ReactNode, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  asOfDateForBudgetMonth,
  buildHistoryMonthKeysFromRange,
  normalizeBudgetHistoryRange,
  useBudgetUtilizationHistory,
} from './useBudgetUtilizationHistory'

const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMocks.customFetch }))

vi.mock('@/hooks/useLocalDateKey', async () => {
  const actual =
    await vi.importActual<typeof import('@/hooks/useLocalDateKey')>('@/hooks/useLocalDateKey')
  return {
    ...actual,
    getLocalDateKey: () => '2026-08-15',
    getLocalMonthKey: () => '2026-08',
  }
})

beforeEach(() => fetchMocks.customFetch.mockReset())

describe('buildHistoryMonthKeysFromRange', () => {
  it('returns inclusive ascending months for a date range', () => {
    expect(buildHistoryMonthKeysFromRange('2026-03-15', '2026-08-01')).toEqual([
      '2026-03',
      '2026-04',
      '2026-05',
      '2026-06',
      '2026-07',
      '2026-08',
    ])
  })

  it('returns a single month when start and end share a month', () => {
    expect(buildHistoryMonthKeysFromRange('2026-08-01', '2026-08-31')).toEqual(['2026-08'])
  })

  it('returns empty when the range is inverted', () => {
    expect(buildHistoryMonthKeysFromRange('2026-08-01', '2026-03-01')).toEqual([])
  })
})

describe('normalizeBudgetHistoryRange', () => {
  it('expands the queried months and keeps the current end month MTD', () => {
    expect(normalizeBudgetHistoryRange('2026-03-18', '2026-08-04', '2026-08-15')).toEqual({
      startDate: '2026-03-01',
      endDate: '2026-08-15',
      startMonth: '2026-03',
      endMonth: '2026-08',
    })
  })

  it('uses month end when the selected end month is complete', () => {
    expect(normalizeBudgetHistoryRange('2026-03-18', '2026-06-04', '2026-08-15')).toEqual({
      startDate: '2026-03-01',
      endDate: '2026-06-30',
      startMonth: '2026-03',
      endMonth: '2026-06',
    })
  })
})

describe('asOfDateForBudgetMonth', () => {
  it('uses today for the current month', () => {
    expect(asOfDateForBudgetMonth('2026-08', '2026-08-01')).toBe('2026-08-01')
  })

  it('uses the last day for completed months', () => {
    expect(asOfDateForBudgetMonth('2026-04', '2026-08-01')).toBe('2026-04-30')
  })

  it('caps future months at today', () => {
    expect(asOfDateForBudgetMonth('2026-10', '2026-08-01')).toBe('2026-08-01')
  })
})

describe('useBudgetUtilizationHistory', () => {
  it('loads one batch and excludes the incomplete month from average spend', async () => {
    fetchMocks.customFetch.mockResolvedValue({
      start_month: '2026-07',
      end_month: '2026-08',
      assume_total: 20_000,
      points: [
        {
          month: '2026-07',
          spent: 10_000,
          total_amount: 20_000,
          utilization_pct: 50,
          currency: 'HKD',
          source_type: 'override',
          source_revision: 'plan-july',
          period_state: 'complete',
        },
        {
          month: '2026-08',
          spent: 30_000,
          total_amount: 20_000,
          utilization_pct: 150,
          currency: 'HKD',
          source_type: 'assumed',
          source_revision: 'assumed-august',
          period_state: 'current',
        },
      ],
    })
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: queryClient }, children)

    const { result } = renderHook(
      () =>
        useBudgetUtilizationHistory({
          timezone: 'Asia/Hong_Kong',
          startDate: '2026-07-18',
          endDate: '2026-08-04',
        }),
      { wrapper }
    )

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(fetchMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/plan/history?start_month=2026-07-01&end_month=2026-08-01&as_of_date=2026-08-15&assume_total=20000',
      expect.objectContaining({ method: 'GET' })
    )
    expect(result.current.averageSpent).toBe(10_000)
    expect(result.current.medianSpent).toBe(10_000)
    expect(result.current.averageUtilizationPct).toBe(50)
  })

  it('uses the six completed months’ median and shares category-scoped amounts from one batch', async () => {
    fetchMocks.customFetch.mockResolvedValue({
      points: [0, 100, 200, 300, 400, 9_000, 99_000].map((spent, index) => ({
        month: `2026-${String(index + 2).padStart(2, '0')}`,
        spent,
        comparable_spent: spent / 3,
        comparable_as_of_date: `2026-${String(index + 2).padStart(2, '0')}-15`,
        categories: [{ category_id: 'food', spent: spent / 10, comparable_spent: 1 }],
        total_amount: 20_000,
        utilization_pct: spent / 200,
        currency: 'HKD',
        source_type: 'override',
        source_revision: 'history',
        period_state: index === 6 ? 'current' : 'complete',
      })),
    })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: queryClient }, children)
    const { result, rerender } = renderHook(
      ({ categoryId }: { categoryId?: string }) =>
        useBudgetUtilizationHistory({
          timezone: 'Asia/Hong_Kong',
          startDate: '2026-02-01',
          endDate: '2026-08-15',
          categoryId,
        }),
      { wrapper, initialProps: { categoryId: 'food' } as { categoryId?: string } }
    )
    await waitFor(() => expect(result.current.isLoading).toBe(false))
    expect(result.current.medianSpent).toBe(25)
    expect(result.current.points[1].comparableSpent).toBe(1)
    expect(result.current.points[1].totalAmount).toBeNull()
    rerender({ categoryId: undefined })
    expect(result.current.medianSpent).toBe(250)
    expect(result.current.averageSpent).not.toBe(250)
    expect(fetchMocks.customFetch).toHaveBeenCalledTimes(1)
  })
})
