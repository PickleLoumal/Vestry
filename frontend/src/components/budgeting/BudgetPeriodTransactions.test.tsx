import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { BudgetPeriodTransactions } from './BudgetPeriodTransactions'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'

const fetch = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetch }))

const plan = {
  period_start: '2026-10-01',
  period_end: '2026-10-31',
  as_of_date: '2026-10-16',
} as BudgetPlanResponse
const transaction = {
  id: 'one',
  description: 'Coffee',
  date: '2026-10-11',
  amount: 32.5,
  currency: 'HKD',
  type: 'expense',
  source_account: 'Card',
  source_account_id: 'card-1',
}
function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(<BudgetPeriodTransactions plan={plan} categoryId="food" />, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  })
}
beforeEach(() => {
  fetch.mockReset()
})

describe('budget period transactions', () => {
  it('shows five rows and a scoped See all link without retaining rows from another category or month', async () => {
    fetch.mockImplementation(async (url: string) => {
      const params = new URL(url, 'http://localhost').searchParams
      if (params.get('root_category_id') !== 'food' || params.get('start_date') !== '2026-10-01') {
        return new Promise(() => {})
      }
      return {
        transactions: Array.from({ length: 6 }, (_, i) => ({
          ...transaction,
          id: String(i),
          description: i === 0 ? 'Coffee' : `Purchase ${i}`,
        })),
        page: Number(params.get('page')),
        limit: 5,
        total: 21,
      }
    })
    const { rerender } = setup()
    expect(screen.queryByText('Loading transactions…')).not.toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Period transactions' })).toHaveAttribute(
      'aria-busy',
      'true'
    )
    expect(await screen.findByText('Coffee')).toBeVisible()
    expect(screen.getAllByLabelText('32.50 HKD')).toHaveLength(5)
    const params = new URL(fetch.mock.calls[0][0], 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toEqual({
      page: '1',
      limit: '5',
      root_category_id: 'food',
      start_date: '2026-10-01',
      end_date: '2026-10-16',
    })
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
    expect(screen.queryByText('Purchase 5')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'See all' })
    expect(link).toHaveAttribute(
      'href',
      '/transactions?category=food&start_date=2026-10-01&end_date=2026-10-16'
    )
    expect(screen.getAllByRole('button', { name: 'Account Card' })).toHaveLength(5)
    rerender(<BudgetPeriodTransactions plan={plan} categoryId="shopping" />)
    expect(screen.queryByText('Coffee')).not.toBeInTheDocument()
    expect(screen.queryByText('Lunch')).not.toBeInTheDocument()
    rerender(
      <BudgetPeriodTransactions
        plan={{ ...plan, period_start: '2026-09-01', period_end: '2026-09-30' }}
        categoryId="food"
      />
    )
    expect(screen.queryByText('Coffee')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(fetch.mock.calls.some(([url]) => String(url).includes('end_date=2026-09-30'))).toBe(
        true
      )
    )
  })

  it('distinguishes empty results from failures and retries failed reads', async () => {
    fetch.mockRejectedValueOnce(new Error('offline'))
    fetch.mockResolvedValue({ transactions: [], total: 0, page: 1, limit: 5 })
    setup()
    expect(await screen.findByRole('alert')).toHaveTextContent('Unable to load')
    expect(screen.queryByText('No transactions in this period.')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('No transactions in this period.')).toBeVisible()
  })
  it('shares prefetched pages, restores cached categories immediately and refreshes after ledger invalidation', async () => {
    fetch.mockImplementation(async (url: string) => ({
      transactions: url.includes('root_category_id=food') ? [transaction] : [],
      page: 1,
      limit: 5,
      total: url.includes('root_category_id=food') ? 1 : 0,
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    await client.prefetchInfiniteQuery(budgetPeriodTransactionsQuery(plan, 'food'))
    const { rerender, unmount } = render(
      <BudgetPeriodTransactions plan={plan} categoryId="food" />,
      {
        wrapper: ({ children }) => (
          <QueryClientProvider client={client}>
            <MemoryRouter>{children}</MemoryRouter>
          </QueryClientProvider>
        ),
      }
    )
    expect(screen.getByText('Coffee')).toBeVisible()
    expect(fetch).toHaveBeenCalledTimes(1)
    rerender(<BudgetPeriodTransactions plan={plan} categoryId="shopping" />)
    expect(await screen.findByText('No transactions in this period.')).toBeVisible()
    rerender(<BudgetPeriodTransactions plan={plan} categoryId="food" />)
    expect(screen.getByText('Coffee')).toBeVisible()
    expect(screen.getByRole('region', { name: 'Period transactions' })).toHaveAttribute(
      'aria-busy',
      'false'
    )
    expect(fetch).toHaveBeenCalledTimes(2)
    fetch.mockResolvedValue({
      transactions: [{ ...transaction, description: 'Updated coffee' }],
      page: 1,
      limit: 5,
      total: 1,
    })
    await act(() => client.invalidateQueries({ queryKey: ['transactions'] }))
    expect(await screen.findByText('Updated coffee')).toBeVisible()
    expect(fetch).toHaveBeenCalledTimes(3)
    unmount()
    client.clear()
  })
})
