import { getSingularPatch } from '@pierre/diffs'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { MemoryUpdateSidebar } from './MemoryUpdateSidebar'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/components/memory/MemoryContent', () => ({
  MemoryContent: ({ content }: { content: string }) => <p>{content}</p>,
}))
const change = {
  id: 'finance/subscriptions',
  title: 'Subscriptions',
  kind: 'updated' as const,
  diff: 'diff --git a/topic.md b/topic.md\n--- a/topic.md\n+++ b/topic.md\n@@ -1 +1 @@\n-old\n+new\n',
  references: [
    {
      path: 'notes/user/note.md',
      label: 'Subscription changes',
      line_start: 2,
      line_end: 4,
      citation: 21,
      added: true,
    },
  ],
}
function show(notificationId = 17, references = change.references) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MemoryUpdateSidebar
          key={notificationId}
          notificationId={notificationId}
          userId="owner"
          files={[{ change: { ...change, references }, fileDiff: getSingularPatch(change.diff) }]}
        />
      </MemoryRouter>
    </QueryClientProvider>
  )
}
beforeEach(() => fetcher.mockReset())
it('shows change navigation and loads the selected citation from this notification only', async () => {
  fetcher.mockResolvedValue({
    path: 'notes/user/note.md',
    content: 'Original revision evidence',
    start_line_number: 2,
    truncated: false,
  })
  show()
  expect(screen.getByText('Published')).toBeVisible()
  expect(screen.getByRole('link', { name: /Subscriptions/ })).toHaveAttribute(
    'href',
    '#memory-change-finance/subscriptions'
  )
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: /21.*Subscription changes/ }))
  const dialog = await screen.findByRole('dialog')
  expect(await within(dialog).findByText('Original revision evidence')).toBeVisible()
  expect(fetcher).toHaveBeenCalledWith(
    '/notifications/17/memory-source?topic_id=finance%2Fsubscriptions&citation=21',
    {},
    expect.any(AbortSignal)
  )
})
it('keeps unavailable historical evidence explicit and allows retry', async () => {
  fetcher
    .mockRejectedValueOnce(new Error('not found'))
    .mockResolvedValueOnce({ content: 'Recovered evidence' })
  show(19)
  fireEvent.click(screen.getByRole('button', { name: /Subscription changes/ }))
  expect(await screen.findByRole('alert')).toHaveTextContent('unavailable at this revision')
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  expect(await screen.findByText('Recovered evidence')).toBeVisible()
  expect(
    fetcher.mock.calls.every(([url]) => url.startsWith('/notifications/19/memory-source'))
  ).toBe(true)
})
it('does not substitute unrelated page sources for an update without references', () => {
  show(20, [])
  expect(screen.getByText('No references in the changed content.')).toBeVisible()
  expect(fetcher).not.toHaveBeenCalled()
})

it('collapses and reopens the reference group without requesting evidence', async () => {
  show()
  const group = screen.getByRole('button', { name: /References\s*1/ })
  expect(group).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('button', { name: /Subscription changes/ })).toBeVisible()
  expect(screen.queryByText('notes/user')).not.toBeInTheDocument()
  fireEvent.click(group)
  expect(group).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByRole('button', { name: /Subscription changes/ })).not.toBeInTheDocument()
  fireEvent.click(group)
  await waitFor(() =>
    expect(screen.getByRole('button', { name: /Subscription changes/ })).toBeVisible()
  )
  expect(fetcher).not.toHaveBeenCalled()
})
