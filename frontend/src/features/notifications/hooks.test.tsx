import { QueryClient, QueryClientProvider, type InfiniteData } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { Notification, NotificationPage } from '@/shared/api/generated/model'
import { useNotificationCount, useNotificationRead, useNotificationState } from './hooks'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner', authenticated: true } }),
}))
const countKey = ['notifications', 'owner', 'count']
const listKey = ['notifications', 'owner', 'list', [], false, false, false]
const page: NotificationPage = {
  items: [{ id: 1, read_at: null } as Notification],
  next_cursor: 1,
  unread_count: 5,
}
function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  client.setQueryData(countKey, page)
  client.setQueryData(listKey, { pages: [page], pageParams: [undefined] })
  const view = renderHook(
    () => ({
      count: useNotificationCount(),
      read: useNotificationRead(),
      state: useNotificationState(),
    }),
    {
      wrapper: ({ children }: PropsWithChildren) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    }
  )
  return { ...view, client }
}
beforeEach(() => {
  fetcher.mockReset()
})

it('updates the sidebar from the acknowledged global count even if reconciliation fails', async () => {
  fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') return { success: true, unread_count: 4 }
    throw new Error('offline after save')
  })
  const { result, client } = setup()
  await act(() => result.current.read.mutateAsync({ ids: [1], read: true }))
  await waitFor(() => expect(result.current.count.data).toBe(4))
  const data = client.getQueryData<InfiniteData<NotificationPage>>(listKey)!
  expect(data.pages[0].items[0].read_at).not.toBeNull()
  expect(data.pages[0].unread_count).toBe(4)
  // Repeating the acknowledgement must not decrement twice.
  await act(() => result.current.read.mutateAsync({ ids: [1], read: true }))
  expect(result.current.count.data).toBe(4)
})

it('clears the last unread badge without waiting for a background count request', async () => {
  let resolve!: (page: NotificationPage) => void
  fetcher.mockImplementation((_url: string, options?: RequestInit) =>
    options?.method === 'PATCH'
      ? Promise.resolve({ success: true, unread_count: 0 })
      : new Promise<NotificationPage>((done) => {
          resolve = done
        })
  )
  const { result, client } = setup()
  client.setQueryData(countKey, { ...page, unread_count: 1 })
  act(() => result.current.read.mutate({ ids: [1], read: true }))
  await waitFor(() => expect(result.current.count.data).toBe(0))
  await act(async () => resolve({ ...page, unread_count: 0 }))
})

it('leaves the badge and row unread when saving fails', async () => {
  fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') throw new Error('save failed')
    return page
  })
  const { result, client } = setup()
  await act(async () => {
    await expect(result.current.read.mutateAsync({ ids: [1], read: true })).rejects.toThrow(
      'save failed'
    )
  })
  expect(result.current.count.data).toBe(5)
  expect(
    client.getQueryData<InfiniteData<NotificationPage>>(listKey)!.pages[0].items[0].read_at
  ).toBeNull()
})

it('uses the same count acknowledgement for unread, snooze and delete actions', async () => {
  let count = 6
  fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') return { success: true, unread_count: count }
    throw new Error('offline after save')
  })
  const { result } = setup()
  await act(() => result.current.read.mutateAsync({ ids: [1], read: false }))
  await waitFor(() => expect(result.current.count.data).toBe(6))
  count = 5
  await act(() =>
    result.current.state.mutateAsync({ ids: [1], snoozed_until: '2099-01-01T00:00:00Z' })
  )
  await waitFor(() => expect(result.current.count.data).toBe(5))
  count = 4
  await act(() => result.current.state.mutateAsync({ ids: [2], delete: true }))
  await waitFor(() => expect(result.current.count.data).toBe(4))
})
