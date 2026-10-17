import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, waitFor, cleanup, screen, within, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { disposeHighlighter } from '@pierre/diffs'
import { afterEach, expect, it, vi } from 'vitest'
vi.mock('@pierre/diffs/react', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@pierre/diffs/react')>()
  return {
    ...actual,
    WorkerPoolContextProvider: ({ children }: { children: import('react').ReactNode }) => children,
  }
})
import { NotificationMemoryDiff } from './NotificationMemoryDiff'
const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { id: 'owner', authenticated: true, timezone: 'Asia/Hong_Kong' },
  }),
}))
afterEach(async () => {
  cleanup()
  await disposeHighlighter()
})
it('shows the selected revision diff and replaces it when selection changes', async () => {
  fetcher.mockImplementation(async (url: string) =>
    url.includes('/memory-source?')
      ? {
          content: 'Original revision evidence',
          path: 'notes/user/source.md',
          start_line_number: 1,
          truncated: false,
        }
      : url.startsWith('/memory/topic-history')
        ? { items: [], head: null, next_offset: null }
        : [
            {
              id: 'finance/subscriptions',
              title: 'Subscriptions',
              kind: 'updated',
              body_after: `**${url.includes('/1/') ? 'First' : 'Second'} revision**\n\nUnchanged complete paragraph outside the diff. [cite:1]`,
              sources_after: [
                {
                  path: 'notes/user/source.md',
                  line_start: 1,
                  line_end: 1,
                  label: 'Evidence',
                },
              ],

              diff: `diff --git a/topic.md b/topic.md\n--- a/topic.md\n+++ b/topic.md\n@@ -1 +1 @@\n-old\n+${url.includes('/1/') ? 'first update' : 'second update'}\n`,
            },
          ]
  )
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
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
  const toggle = await screen.findByRole('button', {
    name: 'Show changes for Subscriptions',
  })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(container.querySelector('diffs-container')).toBeNull()
  fireEvent.click(toggle)
  await waitFor(() => expect(body()).toContain('first update'))
  const article = screen.getByRole('article', { name: 'Memory content' })
  expect(within(article).getByText('First revision').tagName).toBe('STRONG')
  expect(article).toHaveTextContent('Unchanged complete paragraph outside the diff.')
  expect(article.compareDocumentPosition(container.querySelector('diffs-container')!)).toBe(
    Node.DOCUMENT_POSITION_FOLLOWING
  )
  fireEvent.click(within(article).getByRole('button', { name: 'Open source 1' }))
  expect(await screen.findByText('Original revision evidence')).toBeInTheDocument()
  expect(fetcher).toHaveBeenCalledWith(
    '/notifications/1/memory-source?topic_id=finance%2Fsubscriptions&citation=1',
    {},
    expect.any(AbortSignal)
  )
  fireEvent.keyDown(screen.getByRole('dialog'), {
    key: 'Escape',
    code: 'Escape',
  })
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(
    within(screen.getByRole('heading', { name: 'Notification title' })).getByRole('link')
  ).toHaveAttribute('href', '/memory?topic=finance%2Fsubscriptions')
  await waitFor(() =>
    expect(container.querySelector('[data-notification-detail-loading]')).toBeNull()
  )
  rerender(view(2))
  expect(container.querySelector('[data-notification-detail-loading]')).not.toBeNull()
  const nextToggle = await screen.findByRole('button', {
    name: 'Show changes for Subscriptions',
  })
  expect(nextToggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(nextToggle)
  await waitFor(() => expect(body()).toContain('second update'))
  await waitFor(() =>
    expect(container.querySelector('[data-notification-detail-loading]')).toBeNull()
  )
  expect(body()).not.toContain('first update')
  expect(screen.getByRole('article', { name: 'Memory content' })).toHaveTextContent(
    'Second revision'
  )
  expect(screen.getByRole('article', { name: 'Memory content' })).not.toHaveTextContent(
    'First revision'
  )
  const fetchCount = fetcher.mock.calls.length
  rerender(view(1))
  fireEvent.click(
    await screen.findByRole('button', {
      name: 'Show changes for Subscriptions',
    })
  )
  await waitFor(() => expect(body()).toContain('first update'))
  expect(fetcher.mock.calls.length).toBe(fetchCount)
  client.clear()
})

it('refreshes prose, reference labels and excerpts when the same notification changes revision', async () => {
  let revision = 'Original'
  fetcher.mockImplementation(async (url: string) => {
    if (url.startsWith('/memory/topic-history')) return { items: [], head: null, next_offset: null }
    if (url.includes('/memory-source?')) {
      return {
        content: `${revision} source excerpt`,
        path: 'notes/user/source.md',
        start_line_number: 1,
        truncated: false,
      }
    }
    const source = {
      path: 'notes/user/source.md',
      line_start: 1,
      line_end: 1,
      label: `${revision} reference`,
    }
    return [{
      id: 'finance/cash',
      title: 'Cash arrangements',
      kind: 'updated',
      body_after: `${revision} customer memory. [cite:1]`,
      sources_after: [source],
      references: [{ ...source, citation: 1, added: true }],
      diff: `diff --git a/topic.md b/topic.md\n--- a/topic.md\n+++ b/topic.md\n@@ -1 +1 @@\n-old\n+${revision}\n`,
    }]
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (revisionKey: string) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <NotificationMemoryDiff notificationId={709} revisionKey={revisionKey} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const { rerender } = render(view('memory:old'))
  expect(await screen.findByText('Original customer memory.')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Source 1: Original reference' }))
  expect(await screen.findByText('Original source excerpt')).toBeInTheDocument()

  revision = 'Updated'
  rerender(view('memory:new'))
  expect(await screen.findByText('Updated customer memory.')).toBeInTheDocument()
  expect(screen.queryByText('Original customer memory.')).not.toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Source 1: Original reference' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Source 1: Updated reference' }))
  expect(await screen.findByText('Updated source excerpt')).toBeInTheDocument()
  expect(screen.queryByText('Original source excerpt')).not.toBeInTheDocument()
  client.clear()
})
