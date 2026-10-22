import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import { useSubscriptionYearChargeCount } from './ledger'

const mocks = vi.hoisted(() => ({ count: vi.fn() }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api/generated/endpoints/transactions/transactions', () => ({
  readSubscriptionChargeCountsTransactionsSubscriptionChargeCountsGet: mocks.count,
}))

it('shares one identity-only count read across visible subscription cards', async () => {
  mocks.count.mockResolvedValue({ counts: { one: 3 }, transaction_limit: 500 })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = renderHook(
    () => [useSubscriptionYearChargeCount('one'), useSubscriptionYearChargeCount('zero')],
    { wrapper: ({ children }: { children: ReactNode }) =>
      <QueryClientProvider client={client}>{children}</QueryClientProvider> },
  )
  try {
    await waitFor(() => expect(view.result.current).toEqual([3, 0]))
    expect(mocks.count).toHaveBeenCalledOnce()
    expect(mocks.count.mock.calls[0][0]).toMatchObject({ transaction_limit: 500 })
    expect(mocks.count.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal)
  } finally {
    view.unmount()
    client.clear()
  }
})
