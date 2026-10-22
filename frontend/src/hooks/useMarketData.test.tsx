import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api'
import { useMarketData } from './useMarketData'

vi.mock('@/shared/api', () => ({ customFetch: vi.fn() }))
afterEach(() => vi.clearAllMocks())

it('waits for authenticated admission before requesting protected market data', async () => {
  const data = { fx_rates: [], indices: [], crypto: [], timestamp: 'now' }
  vi.mocked(customFetch).mockResolvedValue(data)
  const client = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  const hook = renderHook(({ enabled }) => useMarketData(enabled), { initialProps: { enabled: false }, wrapper })
  expect(customFetch).not.toHaveBeenCalled()
  hook.rerender({ enabled: true })
  await waitFor(() => expect(hook.result.current.marketData).toEqual(data))
  expect(customFetch).toHaveBeenCalledTimes(1)
  hook.unmount(); client.clear()
})

it('shares the query across consumers and keeps malformed responses unavailable', async () => {
  vi.mocked(customFetch).mockResolvedValue({ indices: [] })
  const client = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  const hook = renderHook(() => ({ first: useMarketData(), second: useMarketData() }), { wrapper })
  await waitFor(() => expect(hook.result.current.first.marketLoading).toBe(false))
  expect(hook.result.current.first.marketData).toBeNull()
  expect(hook.result.current.second.marketData).toBeNull()
  expect(customFetch).toHaveBeenCalledTimes(1)
  hook.unmount(); client.clear()
})
