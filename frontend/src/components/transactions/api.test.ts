import { toastIcons } from '@/components/ui/toast-icons'
import {
  getReadPaymentOccurrencesLedgersPaymentOccurrencesGetQueryKey,
  getReadUpcomingPaymentsLedgersUpcomingPaymentsGetQueryKey,
} from '@/shared/api/generated/endpoints/ledgers/ledgers'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { type ReactNode, createElement } from 'react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { PERIOD_PRESET_OPTIONS } from './PeriodSelector'
import { getPeriodDates } from './periodRange'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: apiMocks.customFetch }))

import { prefetchOverviewPresetData } from '@/pages/quant/overviewPeriodPrefetch'
import {
  invalidateLedgerDerivedQueries,
  quantKeys,
  undoCreatedTransaction,
  undoUpdatedTransaction,
  useBookkeepingSuggestions,
  useCategoryMatrix,
  useDeleteTransaction,
  useQuantDeepscan,
  useQuantOverviewPeriod,
  useTransactionAccounts,
  useTransactionSummary,
  useTransactionsList,
  useTransactionsInfiniteList,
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

describe('useDeleteTransaction', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('deletes a payment and refreshes transaction, account and statement data', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: true })
    const queryClient = new QueryClient()
    const keys = [['transactions'], ['/accounts/'], ['accounts', 'card-1', 'statements']]
    for (const key of keys) queryClient.setQueryData(key, [])
    const { result } = renderHook(() => useDeleteTransaction(), {
      wrapper: ({ children }) =>
        createElement(QueryClientProvider, { client: queryClient }, children),
    })

    await result.current.mutateAsync({
      id: 'payment-1',
      journal_entry_id: 'journal-1',
      description: 'Payment',
    })

    expect(apiMocks.customFetch).toHaveBeenCalledWith(
      '/transactions/payment-1?expected_journal_entry_id=journal-1',
      { method: 'DELETE' }
    )
    for (const key of keys) expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
  })

  it('rejects an unsuccessful deletion instead of reporting success', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: false, message: 'Transaction not found' })
    const { result } = renderHook(() => useDeleteTransaction(), { wrapper: queryWrapper })

    await expect(
      result.current.mutateAsync({ id: 'missing', journal_entry_id: 'journal-1', description: '' })
    ).rejects.toThrow('Transaction not found')
  })

  it('keeps Undo working after the deleted row unmounts and prevents duplicate requests', async () => {
    const notify = vi.spyOn(toast, 'success')
    const dismiss = vi.spyOn(toast, 'dismiss')
    const queryClient = new QueryClient()
    apiMocks.customFetch.mockResolvedValueOnce({ success: true })
    const { result, unmount } = renderHook(() => useDeleteTransaction(), {
      wrapper: ({ children }) =>
        createElement(QueryClientProvider, { client: queryClient }, children),
    })
    await act(async () => {
      await result.current.mutateAsync({
        id: 'payment-1',
        journal_entry_id: 'journal-1',
        description: 'Payment',
      })
    })
    const notification = notify.mock.calls.find(([title]) => title === 'Transaction deleted')?.[1]
    unmount()
    queryClient.setQueryData(['accounts', 'card-1', 'statements'], [])
    const restore = deferred<{ success: boolean }>()
    apiMocks.customFetch.mockReturnValueOnce(restore.promise)
    render(notification?.cancel as ReactNode)
    const undo = screen.getByRole('button', { name: 'Undo' })
    fireEvent.click(undo)
    fireEvent.click(undo)
    expect(undo).toBeDisabled()
    expect(undo).toHaveTextContent('Undo')
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(2)
    expect(apiMocks.customFetch).toHaveBeenLastCalledWith('/transactions/payment-1/restore', {
      method: 'POST',
      body: { expected_journal_entry_id: 'journal-1' },
    })
    await act(async () => restore.resolve({ success: true }))
    expect(queryClient.getQueryState(['accounts', 'card-1', 'statements'])?.isInvalidated).toBe(
      true
    )
    expect(notify).toHaveBeenCalledWith('Transaction restored', { icon: toastIcons.undo })
    expect(dismiss).toHaveBeenCalled()
    notify.mockRestore()
    dismiss.mockRestore()
  })

  it('reports restore failure without claiming success and allows retry', async () => {
    const notify = vi.spyOn(toast, 'success')
    const error = vi.spyOn(toast, 'error')
    apiMocks.customFetch.mockResolvedValueOnce({ success: true })
    const { result } = renderHook(() => useDeleteTransaction(), { wrapper: queryWrapper })
    await act(async () => {
      await result.current.mutateAsync({
        id: 'tx-1',
        journal_entry_id: 'journal-1',
        description: 'Lunch',
      })
    })
    const notification = notify.mock.calls.find(([title]) => title === 'Transaction deleted')?.[1]
    render(notification?.cancel as ReactNode)
    apiMocks.customFetch.mockRejectedValueOnce(new Error('Network unavailable'))
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(error).toHaveBeenCalledWith('Could not undo deletion', {
        description: 'Network unavailable',
      })
    )
    expect(notify).not.toHaveBeenCalledWith('Transaction restored', { icon: toastIcons.undo })
    expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled()
    apiMocks.customFetch.mockResolvedValueOnce({ success: true })
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(notify).toHaveBeenCalledWith('Transaction restored', { icon: toastIcons.undo })
    )
    notify.mockRestore()
    error.mockRestore()
  })
})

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
      const useAccountRead = kind === 'list' ? useTransactionsList : useTransactionSummary
      const { result, rerender } = renderHook(
        ({ accountId }) => useAccountRead({ accountId, limit: 10, page: 1 }),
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

  it('shows a retained period immediately on return, even while stale data refreshes', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const key = quantKeys.overviewPeriod('2026-10-01', '2026-10-15')
    const cached = { marker: 'cached' }
    client.setQueryData(key, cached, { updatedAt: Date.now() - 10 * 60_000 })
    const request = deferred<object>()
    apiMocks.customFetch.mockReturnValue(request.promise)
    const wrapper = ({ children }: { children: ReactNode }) => createElement(QueryClientProvider, { client }, children)
    const first = renderHook(() => useQuantOverviewPeriod('2026-10-01', '2026-10-15'), { wrapper })
    expect(first.result.current.data).toBe(cached)
    expect(first.result.current.isPending).toBe(false)
    first.unmount()
    const returned = renderHook(() => useQuantOverviewPeriod('2026-10-01', '2026-10-15'), { wrapper })
    expect(returned.result.current.data).toBe(cached)
    expect(returned.result.current.isPending).toBe(false)
    expect(returned.result.current.isFetching).toBe(true)
    request.resolve({ marker: 'updated' })
    await waitFor(() => expect(returned.result.current.data).toEqual({ marker: 'updated' }))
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

    expect(apiMocks.customFetch).toHaveBeenCalledTimes(PERIOD_PRESET_OPTIONS.length * 2)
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

  it('keeps manual suggestions idle across input changes and invalidation until refetched', async () => {
    apiMocks.customFetch.mockResolvedValue({})
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children)
    const { result, rerender } = renderHook(
      ({ query }) =>
        useBookkeepingSuggestions({ query, amount: null, type: 'expense', enabled: false }),
      { wrapper, initialProps: { query: 'Morning coffee' } }
    )
    rerender({ query: 'Client lunch' })
    await act(async () => {
      await client.invalidateQueries()
    })
    expect(apiMocks.customFetch).not.toHaveBeenCalled()
    await act(async () => {
      await result.current.refetch()
    })
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(apiMocks.customFetch.mock.calls[0][1].body).toBe(
      JSON.stringify({ query: 'Client lunch', amount: null, transaction_type: 'expense' })
    )
    await act(async () => {
      await client.invalidateQueries()
    })
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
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

function useTestOverview() {
  return useQuantOverviewPeriod('2026-09-01', '2026-09-30')
}

describe('report query cancellation', () => {
  it.each(['deepscan', 'matrix', 'overview'] as const)(
    'aborts unused %s requests',
    async (kind) => {
      apiMocks.customFetch.mockReset().mockImplementation(() => new Promise(() => {}))
      const useReport = {
        deepscan: useQuantDeepscan,
        matrix: useCategoryMatrix,
        overview: useTestOverview,
      }[kind]
      const { unmount } = renderHook(() => useReport(), { wrapper: queryWrapper })
      await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(1))
      const signal = apiMocks.customFetch.mock.calls[0][1].signal as AbortSignal
      expect(signal.aborted).toBe(false)
      unmount()
      expect(signal.aborted).toBe(true)
    }
  )
})

it('drops old currency totals before fetching the new reporting currency', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const key = quantKeys.overviewPeriod('2026-09-01', '2026-09-30')
  client.setQueryData(key, { reporting_currency: 'HKD', expense: 800 })
  client.setQueryData(['unrelated'], { value: 'keep' })
  await invalidateLedgerDerivedQueries(client, { reset: true })
  expect(client.getQueryData(key)).toBeUndefined()
  expect(client.getQueryData(['unrelated'])).toEqual({ value: 'keep' })
})

it('does not display old totals while an active report changes currency', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const key = quantKeys.overviewPeriod('2026-09-01', '2026-09-30')
  client.setQueryData(key, { reporting_currency: 'HKD', expense: 800 })
  const next = deferred<unknown>()
  apiMocks.customFetch.mockReset().mockReturnValue(next.promise)
  const { result } = renderHook(() => useTestOverview(), {
    wrapper: ({ children }) => createElement(QueryClientProvider, { client }, children),
  })
  expect(result.current.data).toEqual({ reporting_currency: 'HKD', expense: 800 })
  act(() => {
    void invalidateLedgerDerivedQueries(client, { reset: true })
  })
  await waitFor(() => expect(result.current.isPending).toBe(true))
  expect(result.current.data).toBeUndefined()
  next.resolve({ reporting_currency: 'USD', expense: 100 })
  await waitFor(() =>
    expect(result.current.data).toEqual({ reporting_currency: 'USD', expense: 100 })
  )
})


it('shares one balance-free account query across transaction consumers', async () => {
  apiMocks.customFetch.mockReset()
  const accounts = [{ id: 'cny', name: 'Cash', type: 'asset', currency_code: 'CNY' }]
  apiMocks.customFetch.mockResolvedValue({ accounts })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const { result, unmount } = renderHook(() => [
    useTransactionAccounts(), useTransactionAccounts(), useTransactionAccounts(),
  ], { wrapper: ({ children }) => createElement(QueryClientProvider, { client }, children) })
  await waitFor(() => expect(result.current.every(q => q.isSuccess)).toBe(true))
  expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
  expect(apiMocks.customFetch).toHaveBeenCalledWith('/transactions/accounts/all', {
    method: 'GET', signal: expect.any(AbortSignal),
  })
  expect(result.current[0].data).toEqual({ source_accounts: accounts, destination_accounts: accounts })
  unmount()
  client.clear()
})

describe('subscription payment history', () => {
  it('loads older scoped pages and never shows another subscription while switching', async () => {
    const pending = deferred<unknown>()
    apiMocks.customFetch.mockImplementation(async (url: string) => {
      const params = new URL(url, 'http://localhost').searchParams
      if (params.get('subscription_id') === 'second') return pending.promise
      const page = Number(params.get('page'))
      return { transactions: [{ id: `payment-${page}` }], total: 2, page, limit: 1 }
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { result, rerender } = renderHook(
      ({ id }) => useTransactionsInfiniteList({ subscriptionId: id, limit: 1 }),
      { initialProps: { id: 'first' }, wrapper: ({ children }) => createElement(QueryClientProvider, { client }, children) }
    )
    await waitFor(() => expect(result.current.data?.pages).toHaveLength(1))
    await act(() => result.current.fetchNextPage())
    await waitFor(() => expect(result.current.data?.pages.flatMap((page) => page.transactions.map((tx) => tx.id))).toEqual(['payment-1', 'payment-2']))
    expect(result.current.hasNextPage).toBe(false)
    rerender({ id: 'second' })
    expect(result.current.data).toBeUndefined()
    await act(async () => pending.resolve({ transactions: [], total: 0, page: 1, limit: 1 }))
    await waitFor(() => expect(result.current.data?.pages[0].transactions).toEqual([]))
    client.clear()
  })
})

describe('installment plan activity', () => {
  it('loads older scoped pages and never shows another installment while switching', async () => {
    const pending = deferred<unknown>()
    apiMocks.customFetch.mockImplementation(async (url: string) => {
      const params = new URL(url, 'http://localhost').searchParams
      if (params.get('installment_id') === 'second') return pending.promise
      const page = Number(params.get('page'))
      return { transactions: [{ id: `payment-${page}` }], total: 2, page, limit: 1 }
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { result, rerender } = renderHook(
      ({ id }) => useTransactionsInfiniteList({ installmentId: id, limit: 1 }),
      { initialProps: { id: 'first' }, wrapper: ({ children }) => createElement(QueryClientProvider, { client }, children) }
    )
    await waitFor(() => expect(result.current.data?.pages).toHaveLength(1))
    await act(() => result.current.fetchNextPage())
    await waitFor(() => expect(result.current.data?.pages.flatMap((page) => page.transactions.map((tx) => tx.id))).toEqual(['payment-1', 'payment-2']))
    expect(result.current.hasNextPage).toBe(false)
    rerender({ id: 'second' })
    expect(result.current.data).toBeUndefined()
    await act(async () => pending.resolve({ transactions: [], total: 0, page: 1, limit: 1 }))
    await waitFor(() => expect(result.current.data?.pages[0].transactions).toEqual([]))
    client.clear()
  })
})
