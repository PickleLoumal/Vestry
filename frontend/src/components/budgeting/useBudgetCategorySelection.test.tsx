import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'
import { useBudgetCategorySelection } from './useBudgetCategorySelection'

const fetch = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetch }))
const plan = {
  period_start: '2026-10-01',
  period_end: '2026-10-31',
  as_of_date: '2026-10-16',
} as BudgetPlanResponse
const page = { transactions: [], total: 0, page: 1, limit: 5 }
function deferred() {
  let resolve!: (value: typeof page) => void
  let reject!: (error: Error) => void
  const promise = new Promise<typeof page>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}
function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(budgetPeriodTransactionsQuery(plan, 'food').queryKey, {
    pages: [page],
    pageParams: [1],
  })
  const hook = renderHook(({ currentPlan }) => useBudgetCategorySelection(currentPlan), {
    initialProps: { currentPlan: plan },
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  })
  return { ...hook, client }
}

describe('budget detail transitions', () => {
  it('keeps the displayed scope until data is ready and ignores out-of-order results', async () => {
    const travel = deferred()
    const shopping = deferred()
    fetch.mockImplementation((url: string) =>
      url.includes('root_category_id=travel') ? travel.promise : shopping.promise
    )
    const { result, client, unmount } = setup()
    act(() => result.current.select('food'))
    act(() => result.current.select('travel'))
    expect(result.current.selectedId).toBe('food')
    expect(result.current.pendingId).toBe('travel')
    act(() => result.current.select('shopping'))
    await act(async () => shopping.resolve(page))
    expect(result.current.selectedId).toBe('shopping')
    expect(result.current.pendingId).toBeNull()
    await act(async () => travel.resolve(page))
    expect(result.current.selectedId).toBe('shopping')
    act(() => result.current.select('travel'))
    expect(result.current.selectedId).toBe('travel')
    expect(result.current.pendingId).toBeNull()
    unmount()
    client.clear()
  })

  it('lets a failed target own its error view, and does not commit results from a previous period', async () => {
    const travel = deferred()
    const shopping = deferred()
    fetch.mockImplementation((url: string) =>
      url.includes('root_category_id=travel') ? travel.promise : shopping.promise
    )
    const { result, client, unmount, rerender } = setup()
    act(() => result.current.select('travel'))
    await act(async () => travel.reject(new Error('offline')))
    await waitFor(() => expect(result.current.selectedId).toBe('travel'))
    expect(
      client.getQueryState(budgetPeriodTransactionsQuery(plan, 'travel').queryKey)?.status
    ).toBe('error')
    expect(result.current.pendingId).toBeNull()
    act(() => result.current.select('shopping'))
    rerender({ currentPlan: { ...plan, as_of_date: '2026-10-17' } })
    expect(result.current.pendingId).toBeNull()
    await act(async () => shopping.resolve(page))
    expect(result.current.selectedId).toBe('travel')
    unmount()
    client.clear()
  })
})
