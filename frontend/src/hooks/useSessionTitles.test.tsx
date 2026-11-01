import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api/fetcher'
import { useSessionTitles } from './useSessionTitles'

vi.mock('@/shared/api/fetcher', () => ({ customFetch: vi.fn() }))

it('resolves a source list in one request and reuses the same lookup after reordering', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.mocked(customFetch).mockResolvedValue({
    titles: { a: '旅行计划', b: '分期还款' },
    statuses: {},
  })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result, rerender, unmount } = renderHook(({ ids }) => useSessionTitles(ids), {
    initialProps: { ids: ['b', 'a', 'b'] },
    wrapper,
  })
  await waitFor(() => expect(result.current.data?.titles.a).toBe('旅行计划'))
  expect(customFetch).toHaveBeenCalledWith(
    '/agents/session-titles',
    expect.objectContaining({
      method: 'POST',
      body: { session_ids: ['a', 'b'] },
    })
  )
  rerender({ ids: ['a', 'b'] })
  expect(customFetch).toHaveBeenCalledTimes(1)
  rerender({ ids: [] })
  expect(result.current.fetchStatus).toBe('idle')
  unmount()
  client.clear()
})
