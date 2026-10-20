import { useNotificationRead, useNotifications } from '@/features/notifications/hooks'
import { applyAppUpdatesMessage } from '@/features/updates/AppUpdatesBridge'
import { markFirstEntryWelcomeSeen } from '@/shared/userStorage'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { AppLayout } from './AppLayout'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', async (original) => ({
  ...(await original<typeof import('@/shared/api')>()),
  customFetch: fetcher,
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { id: 'owner', authenticated: true, username: 'owner', timezone: 'Asia/Hong_Kong' },
    status: 'authed',
  }),
}))
vi.mock('@/features/categories/hooks', () => ({ useCategories: () => ({ data: { items: [] } }) }))
vi.mock('@/components/settings/useAccountUsage', () => ({ useAccountUsage: () => ({}) }))
vi.mock('@/components/layout/AppGlobalSearch', () => ({ AppGlobalSearch: () => null }))
vi.mock('@/components/layout/AppLayoutSpendToolbar', () => ({ AppLayoutSpendToolbar: () => null }))
vi.mock('@/components/transactions/TransactionEditorDialog', () => ({
  TransactionEditorDialog: () => null,
}))
vi.mock('@/components/dev/PerformanceMonitor', () => ({ PerformanceMonitor: () => null }))
vi.mock('@/hooks/useDreamProfile', () => ({ useDreamProfileStatus: () => ({ data: null }) }))
vi.mock('@/pages/ChatPage/useEnvironmentContext', () => ({ useEnvironmentContext: () => ({}) }))
vi.mock('@/pages/ChatPage/ChatSessionSidebar', () => ({
  CHAT_SESSION_TAG_FILTERS: [],
  ChatSessionSidebar: () => null,
}))

function ReadAction() {
  useNotifications([], false)
  const read = useNotificationRead()
  return (
    <button type="button" onClick={() => read.mutate({ ids: [1], read: true })}>
      Read notice
    </button>
  )
}

function setup(cachedCount?: number) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  if (cachedCount !== undefined)
    client.setQueryData(['notifications', 'owner', 'count'], {
      items: [],
      next_cursor: null,
      unread_count: cachedCount,
    })
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/notifications']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/notifications" element={<ReadAction />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
  return { client, ...view }
}

beforeEach(() => {
  markFirstEntryWelcomeSeen('owner')
  fetcher.mockReset()
})

it('clears the rendered sidebar badge from the read acknowledgement while its refresh is pending', async () => {
  const refreshes: ((value: unknown) => void)[] = []
  let count = 11
  fetcher.mockImplementation((url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      count = 0
      return Promise.resolve({ success: true, unread_count: count })
    }
    if (url.startsWith('/notifications')) {
      if (count === 0)
        return new Promise((resolve) => {
          refreshes.push(resolve)
        })
      return Promise.resolve({ items: [], next_cursor: null, unread_count: count })
    }
    return Promise.resolve({ count: 0, items: [] })
  })
  const { client, unmount } = setup()
  const link = screen.getByRole('link', { name: /^Notifications/ })
  await waitFor(() => expect(link).toHaveTextContent('11'))
  fireEvent.click(screen.getByRole('button', { name: 'Read notice' }))
  await waitFor(() => expect(link).toHaveTextContent(/^Notifications$/))
  await act(async () => {
    for (const refresh of refreshes) refresh({ items: [], next_cursor: null, unread_count: 0 })
  })
  unmount()
  client.clear()
})

it('clears the rendered sidebar badge after a notification WebSocket hint', async () => {
  let count = 11
  fetcher.mockImplementation(() =>
    Promise.resolve({ items: [], next_cursor: null, unread_count: count, count: 0 })
  )
  const { client, unmount } = setup()
  const link = screen.getByRole('link', { name: /^Notifications/ })
  await waitFor(() => expect(link).toHaveTextContent('11'))
  count = 0
  await act(() =>
    applyAppUpdatesMessage(
      client,
      { schema_version: 1, event: 'notification_projection_changed' },
      'owner'
    )
  )
  await waitFor(() => expect(link).toHaveTextContent(/^Notifications$/))
  unmount()
  client.clear()
})

it('reconciles a stale badge when opening an inbox whose authoritative list is already read', async () => {
  fetcher.mockImplementation(() =>
    Promise.resolve({ items: [], next_cursor: null, unread_count: 0, count: 0 })
  )
  const { client, unmount } = setup(11)
  const link = screen.getByRole('link', { name: /^Notifications/ })
  await waitFor(() => expect(link).toHaveTextContent(/^Notifications$/))
  expect(fetcher.mock.calls.some(([url]) => url === '/notifications?limit=1')).toBe(false)
  unmount()
  client.clear()
})
