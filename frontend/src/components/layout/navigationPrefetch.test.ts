import { transactionsListQueryOptions } from '@/components/transactions/api'
import { transactionListView } from '@/components/transactions/transactionListView'
import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { prefetchNavigationData } from './navigationPrefetch'
import { releaseNavigationQueries } from './navigationQuery'

const fetcher = vi.hoisted(() => vi.fn())
vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetcher }))
const clients: QueryClient[] = []
function client() {
  const value = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 300_000 } },
  })
  clients.push(value)
  return value
}
function reader(values: Record<string, unknown>) {
  return <T>(key: string, fallback: T): T =>
    Object.hasOwn(values, key) ? (values[key] as T) : fallback
}
beforeEach(() => {
  fetcher.mockReset()
  fetcher.mockResolvedValue({ transactions: [], page: 1, total: 5000 })
})
afterEach(() => {
  for (const value of clients.splice(0)) {
    releaseNavigationQueries(value)
    value.clear()
  }
})

describe('navigation first-screen queries', () => {
  it('only waits for the cold journal list and immediately reuses it during a background refresh', async () => {
    const value = client()
    const ready = () => prefetchNavigationData(value, '/transactions', 'UTC', 'user', undefined, undefined, true)
    await ready()
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([expect.stringMatching(/^\/transactions\/list\?/)])
    await value.invalidateQueries({ refetchType: 'none' })
    const list = value.getQueryCache().getAll()[0]!
    let complete!: () => void
    fetcher.mockImplementationOnce(() => new Promise(resolve => { complete = () => resolve({ transactions: [], total: 0 }) }))
    const refresh = value.refetchQueries({ queryKey: list.queryKey })
    await ready()
    expect(list.state.fetchStatus).toBe('fetching')
    expect(fetcher).toHaveBeenCalledTimes(2)
    complete()
    await refresh
  })

  it('warms account identities on Quant without requesting balance analytics', async () => {
    const value = client()
    await prefetchNavigationData(value, '/overview', 'Asia/Hong_Kong', 'user')
    expect(fetcher.mock.calls.some(([url]) => url === '/accounts/identities')).toBe(true)
    expect(fetcher.mock.calls.some(([url]) => url === '/accounts/')).toBe(false)
    expect(fetcher.mock.calls.some(([url]) => url.startsWith('/transactions/list'))).toBe(false)
  })

  it('warms the same lightweight currency roster used by General settings', async () => {
    const value = client()
    await prefetchNavigationData(value, '/settings/general', 'Asia/Hong_Kong', 'user')
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual(expect.arrayContaining(['/accounts/identities']))
    expect(fetcher.mock.calls.some(([url]) => url === '/accounts/')).toBe(false)
    const { accountIdentitiesQueryOptions } = await import('@/shared/api/accountIdentities')
    const count = fetcher.mock.calls.length
    await value.fetchQuery(accountIdentitiesQueryOptions())
    expect(fetcher).toHaveBeenCalledTimes(count)
  })

  it('warms the saved custom range, filters and page using the same cache entry as the page', async () => {
    const value = client()
    const view = transactionListView({
      period: 'custom',
      timezone: 'Asia/Hong_Kong',
      customStartDate: '2026-01-01',
      customEndDate: '2026-10-01',
      accountId: 'bank',
      tags: ['tax'],
      categoryIds: ['food'],
      tagOperator: 'not',
    })
    const state = reader({
      'transactions:period': 'custom',
      'transactions:customStartDate': '2026-01-01',
      'transactions:customEndDate': '2026-10-01',
      'transactions:page': 4,
      'transactions:filterKey': view.filterKey,
    })
    await prefetchNavigationData(
      value,
      '/transactions?account_id=bank&tag=tax&tag=tax&tag=all&category=food&tag_operator=not',
      'Asia/Hong_Kong',
      'user',
      state
    )
    const options = transactionsListQueryOptions({
      ...view.summaryParams,
      page: 4,
      limit: view.limit,
    })
    expect(value.getQueryData(options.queryKey)).toBeDefined()
    const listCalls = fetcher.mock.calls.filter(([url]) => url.startsWith('/transactions/list'))
    expect(listCalls).toHaveLength(1)
    const params = new URL(listCalls[0][0], 'https://vestry.local').searchParams
    expect(Object.fromEntries(params)).toMatchObject({
      page: '4',
      limit: '100',
      account_id: 'bank',
      start_date: '2026-01-01',
      end_date: '2026-10-01',
      tag: 'tax',
      category_id: 'food',
      tag_operator: 'not',
    })
    await value.fetchQuery(options)
    expect(fetcher.mock.calls.filter(([url]) => url.startsWith('/transactions/list'))).toHaveLength(
      1
    )
    expect(fetcher.mock.calls.some(([url]) => url.includes('report'))).toBe(false)
  })

  it('warms the budget-linked date range instead of the saved journal period', async () => {
    await prefetchNavigationData(
      client(),
      '/transactions?category=food&start_date=2026-10-01&end_date=2026-10-16',
      'Asia/Hong_Kong',
      'user',
      reader({ 'transactions:period': 'ytd' })
    )
    const url = fetcher.mock.calls.find(([url]) => url.startsWith('/transactions/list'))![0]
    const params = new URL(url, 'https://vestry.local').searchParams
    expect(params.get('start_date')).toBe('2026-10-01')
    expect(params.get('end_date')).toBe('2026-10-16')
    expect(params.get('category_id')).toBe('food')
    expect(params.get('page')).toBe('1')
  })

  it('starts at page one when the destination filters differ from the saved page', async () => {
    await prefetchNavigationData(
      client(),
      '/transactions?account_id=new-bank',
      'Asia/Hong_Kong',
      'user',
      reader({ 'transactions:page': 5, 'transactions:filterKey': 'old-filter' })
    )
    const url = fetcher.mock.calls.find(([url]) => url.startsWith('/transactions/list'))![0]
    expect(new URL(url, 'https://vestry.local').searchParams.get('page')).toBe('1')
  })

  it('does not repopulate the cache after the authenticated owner has gone away', async () => {
    const value = client()
    await prefetchNavigationData(
      value,
      '/overview',
      'Asia/Hong_Kong',
      'old-user',
      undefined,
      () => false
    )
    expect(fetcher).not.toHaveBeenCalled()
    expect(value.getQueryCache().getAll()).toHaveLength(0)
  })

  it('only warms the bounded account overview reads and reuses fresh entries', async () => {
    const value = client()
    await prefetchNavigationData(value, '/accounts', 'Asia/Hong_Kong', 'user')
    const count = fetcher.mock.calls.length
    expect(count).toBe(4)
    expect(
      fetcher.mock.calls.some(([url]) => url.startsWith('/financial/category-matrix?months=12'))
    ).toBe(true)
    expect(
      fetcher.mock.calls.some(
        ([url]) => url.includes('report') || url.startsWith('/transactions/list')
      )
    ).toBe(false)
    await prefetchNavigationData(value, '/accounts', 'Asia/Hong_Kong', 'user')
    expect(fetcher).toHaveBeenCalledTimes(count)
  })
})
