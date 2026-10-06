import { toastIcons } from '@/components/ui/toast-icons'
import {
  getReadPaymentOccurrencesLedgersPaymentOccurrencesGetQueryKey,
  getReadUpcomingPaymentsLedgersUpcomingPaymentsGetQueryKey,
} from '@/shared/api/generated/endpoints/ledgers/ledgers'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { type ReactNode, createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { PERIOD_PRESET_OPTIONS } from './PeriodSelector'
import { getPeriodDates } from './periodRange'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: apiMocks.customFetch }))

import { prefetchOverviewPresetData } from '@/pages/quant/overviewPeriodPrefetch'
import {
  invalidateLedgerDerivedQueries,
  undoCreatedTransaction,
  undoUpdatedTransaction,
  quantKeys,
  useBookkeepingSuggestions,
  useQuantOverviewPeriod,
  useTransactionSummary,
  useTransactionsList,
} from './api'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve
  })
  return { promise, resolve }
}

describe('undoCreatedTransaction', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('requires the original journal revision when voiding a new transaction', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: true })
    await undoCreatedTransaction('tx 1', 'journal 1')
    expect(apiMocks.customFetch).toHaveBeenCalledWith(
      '/transactions/tx%201?expected_journal_entry_id=journal%201',
      { method: 'DELETE' }
    )
  })

  it('reports an unsuccessful void as a failed undo', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: false, message: 'Transaction changed' })
    await expect(undoCreatedTransaction('tx-1', 'journal-1')).rejects.toThrow('Transaction changed')
  })
})

describe('undoUpdatedTransaction', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('restores only reviewed fields if the approved revision is still current', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: true })
    await undoUpdatedTransaction(
      'tx 1',
      'journal 2',
      { description: 'Before', amount: '100', category_id: 'old-category' },
      ['description', 'amount']
    )
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/transactions/tx%201', {
      method: 'PUT',
      body: {
        description: 'Before',
        amount: '100',
        expected_journal_entry_id: 'journal 2',
      },
    })
  })

  it('does not claim success when the revision has moved', async () => {
    apiMocks.customFetch.mockResolvedValue({
      success: false,
      message: 'Transaction revision conflict',
    })
    await expect(
      undoUpdatedTransaction('tx', 'revision', { amount: 100 }, ['amount'])
    ).rejects.toThrow('Transaction revision conflict')
  })
})

function queryWrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return createElement(QueryClientProvider, { client: queryClient }, children)
}

describe('invalidateLedgerDerivedQueries', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset().mockResolvedValue({
      transactions: [],
      total: 0,
      page: 1,
      limit: 50,
      income: 0,
      expense: 0,
      balance: 0,
      entries: 0,
      currency: 'HKD',
    })
  })

  it('appends repeated tag and category params for list and summary', async () => {
    renderHook(
      () => {
        useTransactionsList({
          accountId: 'account-a',
          tag: ['Fixed Expenses', 'Daily Expenses'],
          categoryId: ['cat-food', 'cat-travel'],
          tagOperator: 'not',
          categoryOperator: 'not',
        })
        useTransactionSummary({
          accountId: 'account-a',
          tag: ['Fixed Expenses', 'Daily Expenses'],
          categoryId: ['cat-food', 'cat-travel'],
          tagOperator: 'not',
          categoryOperator: 'not',
        })
      },
      { wrapper: queryWrapper }
    )

    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(2))
    const urls = apiMocks.customFetch.mock.calls.map(([url]) => String(url))
    for (const url of urls) {
      const params = new URL(url, 'http://vestry.test').searchParams
      expect(params.get('account_id')).toBe('account-a')
      expect(params.getAll('tag')).toEqual(['Fixed Expenses', 'Daily Expenses'])
      expect(params.getAll('category_id')).toEqual(['cat-food', 'cat-travel'])
      expect(params.get('tag_operator')).toBe('not')
      expect(params.get('category_operator')).toBe('not')
    }
  })

  it.each(['list', 'summary'] as const)(
    'never carries %s data across account switches',
    async (kind) => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      apiMocks.customFetch.mockResolvedValueOnce({ transactions: [{ id: 'first' }], total: 1 })
      const next = deferred<unknown>()
      apiMocks.customFetch.mockImplementationOnce(() => next.promise)
      const { result, rerender } = renderHook(
        ({ accountId }) =>
          kind === 'list'
            ? useTransactionsList({ accountId, limit: 10, page: 1 })
            : useTransactionSummary({ accountId }),
        {
          initialProps: { accountId: 'account-a' },
          wrapper: ({ children }) => createElement(QueryClientProvider, { client }, children),
        }
      )
      await waitFor(() => expect(result.current.isSuccess).toBe(true))
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        kind === 'list'
          ? '/transactions/list?page=1&limit=10&account_id=account-a'
          : '/transactions/summary?account_id=account-a',
        expect.objectContaining({ method: 'GET' })
      )
      rerender({ accountId: 'account-b' })
      expect(result.current.data).toBeUndefined()
      next.resolve({ transactions: [], total: 0 })
      await waitFor(() => expect(result.current.isSuccess).toBe(true))
      expect(apiMocks.customFetch).toHaveBeenLastCalledWith(
        kind === 'list'
          ? '/transactions/list?page=1&limit=10&account_id=account-b'
          : '/transactions/summary?account_id=account-b',
        expect.objectContaining({ method: 'GET' })
      )
    }
  )

  it('scopes historical category drilldown to its saved root', async () => {
    renderHook(() => useTransactionsList({ categoryId: 'coffee', rootCategoryId: 'dining' }), {
      wrapper: queryWrapper,
    })
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(1))
    const url = new URL(String(apiMocks.customFetch.mock.calls[0][0]), 'http://vestry.test')
    expect(url.searchParams.get('category_id')).toBe('coffee')
    expect(url.searchParams.get('root_category_id')).toBe('dining')
  })

  it('invalidates the budget plan cache used by the app toolbar', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    queryClient.setQueryData(['/budgets/plan', '2026-05'], { total_amount: 20000 })
    queryClient.setQueryData(['/categories', 'list'], [])

    await invalidateLedgerDerivedQueries(queryClient)

    const queryState = queryClient.getQueryState(['/budgets/plan', '2026-05'])
    expect(queryState?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['/categories', 'list'])?.isInvalidated).toBe(true)
  })

  it('invalidates account statement caches after ledger transaction changes', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    queryClient.setQueryData(
      ['accounts', 'card-1', 'statements'],
      [{ closing_date: '2026-05-14', paid_amount: 4658.67 }]
    )

    await invalidateLedgerDerivedQueries(queryClient)

    const queryState = queryClient.getQueryState(['accounts', 'card-1', 'statements'])
    expect(queryState?.isInvalidated).toBe(true)
  })

  it('invalidates canonical payment-read caches after ledger transaction changes', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const occurrenceKey = getReadPaymentOccurrencesLedgersPaymentOccurrencesGetQueryKey({
      start_date: '2026-06-01',
      end_date: '2026-07-19',
      as_of: '2026-06-19',
    })
    const upcomingKey = getReadUpcomingPaymentsLedgersUpcomingPaymentsGetQueryKey({
      horizon_days: 30,
      include_overdue: true,
    })
    queryClient.setQueryData(occurrenceKey, { items: [] })
    queryClient.setQueryData(upcomingKey, { obligations: [] })

    await invalidateLedgerDerivedQueries(queryClient)

    expect(queryClient.getQueryState(occurrenceKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(upcomingKey)?.isInvalidated).toBe(true)
  })
})

describe('useQuantOverviewPeriod', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset()
  })

  it('keeps the rendered period while an uncached range loads', async () => {
    const firstPeriod = { marker: 'first-period' }
    const secondRequest = deferred<typeof firstPeriod>()
    apiMocks.customFetch
      .mockResolvedValueOnce(firstPeriod)
      .mockReturnValueOnce(secondRequest.promise)

    const { result, rerender } = renderHook(
      ({ startDate, endDate }) => useQuantOverviewPeriod(startDate, endDate),
      {
        wrapper: queryWrapper,
        initialProps: { startDate: '2026-08-01', endDate: '2026-08-23' },
      }
    )

    await waitFor(() => expect(result.current.data).toBe(firstPeriod))

    rerender({ startDate: '2026-06-01', endDate: '2026-08-23' })

    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(2))
    expect(result.current.data).toBe(firstPeriod)
    expect(result.current.isPending).toBe(false)
    expect(result.current.isPlaceholderData).toBe(true)

    secondRequest.resolve({ marker: 'second-period' })
    await waitFor(() => expect(result.current.isPlaceholderData).toBe(false))
  })

  it('warms all six fixed period presets after the first Overview response', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    apiMocks.customFetch.mockImplementation(async (url: string) => ({ url }))

    await prefetchOverviewPresetData(queryClient, 'Asia/Hong_Kong', 5)

    expect(apiMocks.customFetch).toHaveBeenCalledTimes(PERIOD_PRESET_OPTIONS.length * 3)
    for (const option of PERIOD_PRESET_OPTIONS) {
      const range = getPeriodDates(option.value, 'Asia/Hong_Kong')
      if (!range) throw new Error(`Expected a range for ${option.value}`)
      expect(
        queryClient.getQueryData(quantKeys.overviewPeriod(range.start, range.end))
      ).toBeDefined()
    }
  })
})

describe('useBookkeepingSuggestions', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset()
  })

  it('requests suggestions for a single character before an amount is entered', async () => {
    apiMocks.customFetch.mockResolvedValue({})
    renderHook(() => useBookkeepingSuggestions({ query: '饭', amount: null, type: 'expense' }), {
      wrapper: queryWrapper,
    })
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledOnce())
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/transactions/suggest-defaults', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
      body: JSON.stringify({ query: '饭', amount: null, transaction_type: 'expense' }),
    })
  })

  it('publishes only the complete Jev result', async () => {
    const pending = deferred<object>()
    apiMocks.customFetch.mockReturnValue(pending.promise)
    const { result } = renderHook(
      () => useBookkeepingSuggestions({ query: '地铁', amount: null, type: 'expense' }),
      { wrapper: queryWrapper }
    )
    await waitFor(() => expect(result.current.isFetching).toBe(true))
    expect(result.current.data).toBeUndefined()
    const suggestion = { top_account: { id: 'a', name: 'Card' } }
    pending.resolve(suggestion)
    await waitFor(() => expect(result.current.data).toEqual(suggestion))
    expect(result.current.isFetching).toBe(false)
  })

  it('aborts the previous request when the suggestion input changes', async () => {
    const requestSignals: AbortSignal[] = []
    apiMocks.customFetch.mockImplementation((_url: string, options: RequestInit) => {
      const signal = options.signal
      if (signal) requestSignals.push(signal)
      return new Promise((_resolve, reject) => {
        signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
      })
    })

    const { rerender, unmount } = renderHook(
      ({ query }) =>
        useBookkeepingSuggestions({ query, amount: 48, type: 'expense', enabled: true }),
      {
        wrapper: queryWrapper,
        initialProps: { query: 'Morning coffee' },
      }
    )

    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(1))
    rerender({ query: 'Client lunch' })
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(2))

    expect(requestSignals[0]?.aborted).toBe(true)
    unmount()
  })

  it('does not retry failed suggestion requests', async () => {
    apiMocks.customFetch.mockRejectedValue(new Error('provider unavailable'))
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: 3, retryDelay: 0 } },
    })
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: queryClient }, children)

    const { result } = renderHook(
      () =>
        useBookkeepingSuggestions({
          query: 'Morning coffee',
          amount: 48,
          type: 'expense',
          enabled: true,
        }),
      { wrapper }
    )

    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
  })
})

it('loads every account-scoped page instead of truncating statement activity at 500 ledger rows', async () => {
  apiMocks.customFetch.mockReset()
  apiMocks.customFetch
    .mockResolvedValueOnce({ page: 1, total: 3, transactions: [{ id: 'first' }, { id: 'second' }] })
    .mockResolvedValueOnce({ page: 2, total: 3, transactions: [{ id: 'third' }] })
  const { result } = renderHook(
    () => useTransactionsList({ accountId: 'card', limit: 2, allPages: true }),
    { wrapper: queryWrapper }
  )
  await waitFor(() => expect(result.current.data?.transactions).toHaveLength(3))
  expect(apiMocks.customFetch.mock.calls.map(([url]) => url)).toEqual([
    '/transactions/list?page=1&limit=2&account_id=card',
    '/transactions/list?page=2&limit=2&account_id=card',
  ])
  expect(apiMocks.customFetch.mock.calls[1][1].signal).toBeInstanceOf(AbortSignal)
})
