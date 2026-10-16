import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api/fetcher'
import { transactionsListQueryOptions } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import {
  accountPreviewAmount,
  accountRecentTransactionsQueryOptions,
} from './accountTransactionsPreviewQuery'
vi.mock('@/shared/api/fetcher', () => ({ customFetch: vi.fn() }))
const transaction = {
  id: 'one',
  type: 'transfer',
  amount: 90,
  currency: 'USD',
  original_amount: 100,
  original_currency: 'EUR',
  settled_amount: 90,
  settled_currency: 'USD',
  source_account_id: 'source',
  destination_account_id: 'target',
} as TransactionResponse
const rows = Array.from({ length: 8 }, (_, i) => ({ ...transaction, id: String(i) }))

describe('account hover query', () => {
  it('reuses a complete resident account read and preserves its freshness timestamp', async () => {
    const client = new QueryClient()
    const updatedAt = Date.now() - 10_000
    client.setQueryData(
      transactionsListQueryOptions({ accountId: 'source', limit: 500, allPages: true }).queryKey,
      { transactions: rows, total: 8, page: 1, limit: 500 },
      { updatedAt }
    )
    const options = accountRecentTransactionsQueryOptions(client, 'source')
    expect(options.initialData?.transactions).toEqual(rows.slice(0, 5))
    expect(options.initialDataUpdatedAt).toBe(updatedAt)
    await client.fetchQuery(options)
    expect(customFetch).not.toHaveBeenCalled()
    client.clear()
  })
  it('does not reuse filtered, later-page, incomplete or invalidated data', async () => {
    const client = new QueryClient()
    for (const params of [
      { accountId: 'other' },
      { accountId: 'source', page: 2 },
      { accountId: 'source', startDate: '2026-10-01' },
    ]) {
      client.setQueryData(transactionsListQueryOptions(params).queryKey, {
        transactions: rows,
        total: 8,
        page: params.page ?? 1,
        limit: 50,
      })
    }
    client.setQueryData(transactionsListQueryOptions({ accountId: 'source', limit: 3 }).queryKey, {
      transactions: rows.slice(0, 3),
      total: 8,
      page: 1,
      limit: 3,
    })
    expect(accountRecentTransactionsQueryOptions(client, 'source').initialData).toBeUndefined()
    client.setQueryData(
      transactionsListQueryOptions({ accountId: 'source', limit: 500 }).queryKey,
      { transactions: rows, total: 8, page: 1, limit: 500 }
    )
    await client.invalidateQueries({ queryKey: ['transactions'] })
    expect(accountRecentTransactionsQueryOptions(client, 'source').initialData).toBeUndefined()
    client.clear()
  })
  it('uses the selected transfer leg and distinguishes transfer direction', () => {
    expect(accountPreviewAmount(transaction, 'source')).toMatchObject({
      amount: 100,
      currency: 'EUR',
      sign: '-',
      incoming: false,
    })
    expect(accountPreviewAmount(transaction, 'target')).toMatchObject({
      amount: 90,
      currency: 'USD',
      sign: '+',
      incoming: true,
    })
  })
})
