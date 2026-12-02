import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import { invalidateCategoryDerivedQueries } from './hooks'

describe('invalidateCategoryDerivedQueries', () => {
  it('invalidates category consumers after hierarchy changes', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const keys = [
      ['/categories', 'list'],
      ['/transactions', { category: 'food' }],
      ['/budgets/plan', '2026-07'],
      ['/budgets/comparison', { period: '2026-07' }],
      ['/financial/category-matrix'],
      ['financial', 'category-matrix'],
      ['transactions', 'list'],
    ] as const
    for (const key of keys) queryClient.setQueryData(key, {})

    await invalidateCategoryDerivedQueries(queryClient)

    for (const key of keys) {
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
    }
  })
})
