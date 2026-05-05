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
})
