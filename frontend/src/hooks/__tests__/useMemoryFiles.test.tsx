import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { userClient } from '@/lib/userClient'
import { useMemoryEdit, useMemoryWiki } from '../useMemoryFiles'

vi.mock('@/lib/userClient', () => ({
  userClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}))
afterEach(() => vi.useRealTimers())

it('polls waiting work through active updating and stops when ready', async () => {
  vi.useFakeTimers()
  vi.mocked(userClient.get)
    .mockResolvedValueOnce({ state: 'waiting', pages: [] })
    .mockResolvedValueOnce({ state: 'updating', pages: [] })
    .mockResolvedValue({ state: 'ready', pages: [] })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: PropsWithChildren) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result, unmount } = renderHook(() => useMemoryWiki('actor'), { wrapper })
  await act(() => vi.advanceTimersByTimeAsync(1))
  expect(result.current.data?.state).toBe('waiting')
  await act(() => vi.advanceTimersByTimeAsync(2001))
  expect(result.current.data?.state).toBe('updating')
  await act(() => vi.advanceTimersByTimeAsync(2001))
  expect(result.current.data?.state).toBe('ready')
  await act(() => vi.advanceTimersByTimeAsync(60_000))
  expect(userClient.get).toHaveBeenCalledTimes(3)
  unmount()
  client.clear()
})

it.each([
  { data: { title: 'Topic', summary: 'Summary', group: 'projects', body: 'Content' } },
  {
    id: 'projects/topic',
    data: { title: 'Topic', summary: 'Corrected', group: 'projects', body: 'New content' },
  },
  { id: 'projects/topic' },
])('invalidates the current actor search after a memory mutation: %o', async (change) => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(['memory-knowledge', 'actor'], { pages: [] })
  client.setQueryData(['global-search', 'actor', 'topic'], { groups: [] })
  client.setQueryData(['global-search', 'other', 'topic'], { groups: [] })
  const wrapper = ({ children }: PropsWithChildren) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result, unmount } = renderHook(() => useMemoryEdit('actor'), { wrapper })
  await act(() => result.current.mutateAsync(change))
  expect(client.getQueryState(['memory-knowledge', 'actor'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['global-search', 'actor', 'topic'])?.isInvalidated).toBe(true)
  expect(client.getQueryState(['global-search', 'other', 'topic'])?.isInvalidated).toBe(false)
  unmount()
  client.clear()
})
