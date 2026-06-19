import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { invalidateLedgerDerivedQueries } from './api'

describe('invalidateLedgerDerivedQueries', () => {
  it('invalidates the budget plan cache used by the app toolbar', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    queryClient.setQueryData(['/budgets/plan', '2026-05'], { total_amount: 20000 })

    await invalidateLedgerDerivedQueries(queryClient)

    const queryState = queryClient.getQueryState(['/budgets/plan', '2026-05'])
    expect(queryState?.isInvalidated).toBe(true)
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

  it('invalidates payment occurrence caches after ledger transaction changes', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    queryClient.setQueryData(['payment-occurrences', '2026-06-01', '2026-07-19', '2026-06-19'], {
      items: [],
    })

    await invalidateLedgerDerivedQueries(queryClient)

    const queryState = queryClient.getQueryState([
      'payment-occurrences',
      '2026-06-01',
      '2026-07-19',
      '2026-06-19',
    ])
    expect(queryState?.isInvalidated).toBe(true)
  })
})
