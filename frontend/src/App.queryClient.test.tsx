import { useNotificationCount, useNotificationRead } from '@/features/notifications/hooks'
import { applyAppUpdatesMessage } from '@/features/updates/AppUpdatesBridge'
import type { AppUpdatesMessage } from '@/features/updates/AppUpdatesBridge'
import type { NotificationPage, NotificationReadResult } from '@/shared/api/generated/model'
import type { QueryClient } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'

const { clients, fetcher } = vi.hoisted(() => ({ clients: [] as QueryClient[], fetcher: vi.fn() }))
vi.mock('@/shared/api', async (original) => ({
  ...(await original<typeof import('@/shared/api')>()),
  customFetch: fetcher,
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner', authenticated: true }, status: 'authed' }),
  // biome-ignore lint/style/useNamingConvention: exported React component name.
  UserAuthProvider: () => null,
}))
vi.mock('@tanstack/react-query', async (original) => ({
  ...(await original<typeof import('@tanstack/react-query')>()),
  // biome-ignore lint/style/useNamingConvention: exported React component name.
  QueryClientProvider: ({ client }: { client: QueryClient }) => {
    clients.push(client)
    return null
  },
}))

async function applicationClients() {
  const firstPath = './App.tsx?query-client-reload=first'
  const secondPath = './App.tsx?query-client-reload=second'
  const first = await import(/* @vite-ignore */ firstPath)
  const second = await import(/* @vite-ignore */ secondPath)
  const firstView = render(createElement(first.default))
  firstView.unmount()
  const secondView = render(createElement(second.default))
  secondView.unmount()
  expect(clients).toHaveLength(2)
  return [clients[0], clients[1]] as const
}

beforeEach(() => {
  clients.length = 0
  fetcher.mockReset()
})

it('keeps the same query cache when the application module is evaluated again', async () => {
  await applicationClients()
  expect(clients[1]).toBe(clients[0])
})

it('keeps a mounted badge on the cache updated by both the read acknowledgement and WS after module reload', async () => {
  const [before, after] = await applicationClients()
  const { QueryClientProvider: Provider } =
    await vi.importActual<typeof import('@tanstack/react-query')>('@tanstack/react-query')
  let count = 11
  fetcher.mockImplementation(async (_url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      count = 0
      return { success: true, unread_count: count } satisfies NotificationReadResult
    }
    return { items: [], next_cursor: null, unread_count: count } satisfies NotificationPage
  })
  function Badge() {
    const count = useNotificationCount()
    const read = useNotificationRead()
    return (
      <>
        <output data-testid="badge">{count.data}</output>
        <button type="button" onClick={() => read.mutate({ ids: [1], read: true })}>
          Read
        </button>
      </>
    )
  }
  const tree = (client: QueryClient) => (
    <Provider client={client}>
      <Badge />
    </Provider>
  )
  const view = render(tree(before))
  await waitFor(() => expect(screen.getByTestId('badge').textContent).toBe('11'))
  view.rerender(tree(after))
  fireEvent.click(screen.getByRole('button', { name: 'Read' }))
  await waitFor(() =>
    expect(
      after.getQueryData<Pick<NotificationPage, 'unread_count'>>([
        'notifications',
        'owner',
        'count',
      ])?.unread_count
    ).toBe(0)
  )
  await act(async () => {
    await applyAppUpdatesMessage(
      after,
      { schema_version: 1, event: 'notification_projection_changed' } satisfies AppUpdatesMessage,
      'owner'
    )
  })
  await waitFor(() => expect(screen.getByTestId('badge').textContent).toBe('0'))
  view.unmount()
  before.clear()
  after.clear()
})
