import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { MemoryTopicActivity } from './MemoryTopicActivity'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner', authenticated: true } }) }))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
it.each([false, true])('loads Git activity and copies the version (clipboard denied=%s)', async (denied) => {
  const copy = denied
    ? vi.fn().mockRejectedValue(new DOMException('Clipboard denied', 'NotAllowedError'))
    : vi.fn().mockResolvedValue(undefined)
  const legacyCopy = vi.fn(() => {
    expect((document.activeElement as HTMLTextAreaElement).value).toBe('new')
    return true
  })
  Object.defineProperty(document, 'execCommand', { configurable: true, value: legacyCopy })
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: copy } })
  fetcher.mockImplementation(async (url: string) => {
    const params = new URL(url, 'http://localhost').searchParams
    if (params.get('page_id') === 'other') return { head: 'abc', items: [], next_offset: null }
    const older = params.get('offset') === '30'
    if (older) expect(params.get('head')).toBe('abc')
    return { head: 'abc', items: [{ commit: older ? 'old' : 'new', occurred_at: 1760000000, author: 'Vestry', changes: ['更新「类别」', '新增「分期」', '更新摘要', '调整引用来源'], additions: 7, deletions: 3, message: older ? 'Created memory' : 'Updated memory' }], next_offset: older ? null : 30 }
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (topicId: string) => <QueryClientProvider client={client}><MemoryTopicActivity topicId={topicId} /></QueryClientProvider>
  const { rerender } = render(view('finance/subscriptions'))
  expect(await screen.findByText('Updated memory')).toBeInTheDocument()
  expect(screen.getByLabelText('7 lines added')).toHaveTextContent('+7')
  expect(screen.getByLabelText('3 lines deleted')).toHaveTextContent('−3')
  const revision = screen.getByRole('button', { name: 'Updated memory' })
  fireEvent.pointerEnter(revision, { pointerType: 'mouse' })
  expect(await screen.findByRole('tooltip')).toHaveTextContent('Vestry')
  expect(screen.getByRole('tooltip')).toHaveTextContent('1 file changed')
  expect(screen.getByRole('tooltip')).toHaveTextContent('调整引用来源')
  fireEvent.pointerLeave(revision, { pointerType: 'mouse' })
  fireEvent.pointerEnter(screen.getByRole('tooltip'), { pointerType: 'mouse' })
  fireEvent.click(screen.getByRole('button', { name: 'Copy commit hash' }))
  await waitFor(() => expect(copy).toHaveBeenCalledWith('new'))
  if (denied) await waitFor(() => expect(legacyCopy).toHaveBeenCalledWith('copy'))
  else expect(legacyCopy).not.toHaveBeenCalled()
  fireEvent.pointerLeave(screen.getByRole('tooltip'), { pointerType: 'mouse' })
  fireEvent.click(screen.getByRole('button', { name: 'Load more' }))
  expect(await screen.findByText('Created memory')).toBeInTheDocument()
  expect(screen.getAllByRole('listitem')).toHaveLength(2)
  rerender(view('other'))
  expect(screen.queryByText('Updated memory')).not.toBeInTheDocument()
  await waitFor(() => expect(screen.getByText('No activity')).toBeInTheDocument())
  client.clear()
})
