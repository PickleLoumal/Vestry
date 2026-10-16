import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, waitFor, cleanup, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { disposeHighlighter } from '@pierre/diffs'
import { afterEach, expect, it, vi } from 'vitest'
vi.mock('@pierre/diffs/react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@pierre/diffs/react')>()
  return { ...actual, WorkerPoolContextProvider: ({ children }: { children: import('react').ReactNode }) => children }
})
import { NotificationMemoryDiff } from './NotificationMemoryDiff'
const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner', authenticated: true, timezone: 'Asia/Hong_Kong' } }),
}))
afterEach(async () => {
  cleanup()
  await disposeHighlighter()
})
it('shows the selected revision diff and replaces it when selection changes', async () => {
  fetcher.mockImplementation(async (url: string) => url.startsWith('/memory/topic-history') ? { items: [], head: null, next_offset: null } : [
    {
      id: 'finance/subscriptions',
      title: 'Subscriptions',
      kind: 'updated',
      diff: `diff --git a/topic.md b/topic.md\n--- a/topic.md\n+++ b/topic.md\n@@ -1 +1 @@\n-old\n+${url.includes('/1/') ? 'first update' : 'second update'}\n`,
    },
  ])
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (id: number) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <NotificationMemoryDiff notificationId={id} title="Notification title" />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const { container, rerender } = render(view(1))
  const body = () =>
    container.querySelector('diffs-container')?.shadowRoot?.querySelector('pre')?.textContent
  await waitFor(() => expect(body()).toContain('first update'))
  expect(within(screen.getByRole('heading', { name: 'Notification title' })).getByRole('link')).toHaveAttribute('href', '/memory?topic=finance%2Fsubscriptions')
  await waitFor(() => expect(container.querySelector('[data-notification-detail-loading]')).toBeNull())
  rerender(view(2))
  expect(container.querySelector('[data-notification-detail-loading]')).not.toBeNull()
  await waitFor(() => expect(body()).toContain('second update'))
  await waitFor(() => expect(container.querySelector('[data-notification-detail-loading]')).toBeNull())
  expect(body()).not.toContain('first update')
  const fetchCount = fetcher.mock.calls.length
  rerender(view(1))
  await waitFor(() => expect(body()).toContain('first update'))
  expect(fetcher.mock.calls.length).toBe(fetchCount)
  client.clear()
})
