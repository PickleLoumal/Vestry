import type { Notification, NotificationPage } from '@/shared/api/generated/model'
import { type InfiniteData, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { PropsWithChildren } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import {
  useNotificationCount,
  useNotificationRead,
  useNotificationState,
  useNotifications,
} from './hooks'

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

function setupInbox() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(countKey, page)
  const view = renderHook(
    () => ({
      count: useNotificationCount(),
      inbox: useNotifications(['subscription'], true),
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

it('lets a pending badge refresh finish independently of a filtered inbox response', async () => {
  let listResponse!: (value: NotificationPage) => void
  let countResponse!: (value: NotificationPage) => void
  let countSignal!: AbortSignal
  fetcher.mockImplementation((url: string, _options: unknown, signal: AbortSignal) => {
    if (url === '/notifications?limit=1') {
      countSignal = signal
      return new Promise<NotificationPage>((resolve) => {
        countResponse = resolve
      })
    }
    return new Promise<NotificationPage>((resolve) => {
      listResponse = resolve
    })
  })
  const view = setupInbox()
  let refresh!: Promise<void>
  act(() => {
    refresh = view.client.invalidateQueries({ queryKey: countKey })
  })
  await act(async () => {
    listResponse({ ...page, items: [], unread_count: 12 })
  })
  await waitFor(() => expect(view.result.current.inbox.isSuccess).toBe(true))
  expect(view.result.current.count.data).toBe(5)
  expect(countSignal.aborted).toBe(false)
  await act(async () => {
    countResponse({ ...page, unread_count: 0 })
    await refresh
  })
  await waitFor(() => expect(view.result.current.count.data).toBe(0))
  expect(fetcher).toHaveBeenCalledTimes(2)
  view.unmount()
  view.client.clear()
})

it('does not replace a newer acknowledgement with an older list snapshot', async () => {
  let resolve!: (value: NotificationPage) => void
  fetcher.mockImplementation(
    () =>
      new Promise<NotificationPage>((done) => {
        resolve = done
      })
  )
  const view = setupInbox()
  act(() => view.client.setQueryData(countKey, { ...page, unread_count: 0 }))
  await act(async () => {
    resolve(page)
  })
  await waitFor(() => expect(view.result.current.inbox.isSuccess).toBe(true))
  expect(view.result.current.count.data).toBe(0)
  expect(fetcher).toHaveBeenCalledTimes(1)
  view.unmount()
  view.client.clear()
})

it.each(['read', 'state'] as const)(
  'seeds a missing badge snapshot from a %s acknowledgement',
  async (action) => {
    fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
      if (options?.method === 'PATCH') return { success: true, unread_count: 4 }
      throw new Error('offline after save')
    })
    const view = setup()
    act(() => view.client.removeQueries({ queryKey: countKey, exact: true }))
    await act(async () => {
      if (action === 'read') await view.result.current.read.mutateAsync({ ids: [1], read: true })
      else await view.result.current.state.mutateAsync({ ids: [1], delete: true })
    })
    expect(view.client.getQueryData<{ unread_count: number }>(countKey)?.unread_count).toBe(4)
    view.unmount()
    view.client.clear()
  }
)

it.each(['read', 'state'] as const)(
  'reconciles partial %s batch success without refreshing immutable notification details',
  async (action) => {
    let batches = 0
    fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
      if (options?.method === 'PATCH') {
        batches += 1
        if (batches === 2) throw new Error('second batch failed')
        return { success: true, unread_count: 4 }
      }
      return { ...page, unread_count: 4 }
    })
    const view = setup()
    const detailKey = ['notifications', 'owner', 'memory-changes', 1, 'revision-1']
    view.client.setQueryData(detailKey, { content: 'immutable revision' })
    const ids = Array.from({ length: 501 }, (_, index) => index + 1)
    const update = action === 'read' ? { ids, read: true } : { ids, delete: true }
    await act(async () => {
      await expect(view.result.current[action].mutateAsync(update)).rejects.toThrow(
        'second batch failed'
      )
    })
    await waitFor(() => expect(view.result.current.count.data).toBe(4))
    const requests = fetcher.mock.calls.filter(([, options]) => options?.method === 'PATCH')
    expect(requests.map(([url]) => url)).toEqual([
      `/notifications/${action}`,
      `/notifications/${action}`,
    ])
    expect(requests.map(([, options]) => JSON.parse(options.body))).toEqual([
      { ...update, ids: ids.slice(0, 500) },
      { ...update, ids: [501] },
    ])
    expect(view.client.getQueryState(detailKey)?.isInvalidated).toBe(false)
    view.unmount()
    view.client.clear()
  }
)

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

it('does no periodic inbox reads while idle', async () => {
  vi.useFakeTimers()
  try {
    fetcher.mockResolvedValue(page)
    const view = setup()
    await act(async () => vi.advanceTimersByTimeAsync(180_000))
    expect(fetcher).not.toHaveBeenCalled()
    view.unmount()
  } finally {
    vi.useRealTimers()
  }
})

it('wakes at the next snooze deadline once, then remains idle', async () => {
  vi.useFakeTimers()
  try {
    fetcher
      .mockResolvedValueOnce({ ...page, next_snooze_seconds: 2 })
      .mockResolvedValue({ ...page, unread_count: 6, next_snooze_seconds: null })
    const view = setup()
    await act(async () => {
      await view.client.invalidateQueries({ queryKey: countKey })
    })
    expect(fetcher).toHaveBeenCalledTimes(1)
    await act(async () => vi.advanceTimersByTimeAsync(1_000))
    // A read acknowledgement cannot postpone the existing snooze deadline.
    act(() =>
      view.client.setQueryData(countKey, (previous: object) => ({ ...previous, unread_count: 4 }))
    )
    await act(async () => vi.advanceTimersByTimeAsync(1_100))
    expect(view.result.current.count.data).toBe(6)
    expect(fetcher).toHaveBeenCalledTimes(2)
    await act(async () => vi.advanceTimersByTimeAsync(120_000))
    expect(fetcher).toHaveBeenCalledTimes(2)
    view.unmount()
  } finally {
    vi.useRealTimers()
  }
})
