import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'
import { ChatSourceDetail, ChatSourcesBrowsePanel } from '../ChatSourcesBrowsePanel'
import { ChatCsvPreviewProvider } from '../ChatCsvPreview'

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'actor' } }) }))
vi.mock('@/hooks/useMemoryFiles', () => ({
  useMemoryWiki: () => ({ data: { pages: [] } }),
  useMemoryFile: () => ({ data: undefined }),
}))

it('displays a cited topic with its original title and body even when absent from the current catalog', () => {
  const entries = [
    {
      url: '/memory?topic=projects%2Ftest',
      domain: 'Memory',
      title: 'E2E Memory Atlas',
      body: 'The test marker is **amber-47**.',
      kind: 'memory' as const,
      referenceId: 'projects/test',
    },
  ]
  const onSelect = vi.fn()
  const { rerender } = render(
    <MemoryRouter>
      <ChatSourcesBrowsePanel entries={entries} onOpenSource={onSelect} />
    </MemoryRouter>
  )
  expect(screen.queryByLabelText('Memory content')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'E2E Memory Atlas' }))
  expect(onSelect).toHaveBeenCalledWith(entries[0])
  rerender(
    <MemoryRouter>
      <ChatSourceDetail entry={entries[0]} onOpenSource={onSelect} />
    </MemoryRouter>
  )
  const title = screen.getByRole('heading', { name: /E2E Memory Atlas/, level: 1 })
  expect(title).toHaveClass('text-2xl', 'font-medium')
  expect(screen.getByLabelText('Memory content')).toHaveTextContent('The test marker is amber-47.')
  expect(screen.getByText('amber-47').tagName).toBe('STRONG')
  expect(screen.queryByText(/Back to sources/)).not.toBeInTheDocument()
})

it('opens each topic in an independent tab and returns to the unchanged source list', () => {
  const entries = ['Atlas', 'Aurora'].map((title) => ({
    url: `/memory?topic=projects%2F${title.toLowerCase()}`,
    domain: 'Memory',
    title,
    body: `${title} source content.`,
    kind: 'memory' as const,
    referenceId: `projects/${title.toLowerCase()}`,
  }))
  render(
    <MemoryRouter>
      <ChatCsvPreviewProvider sessionId="topic-tabs" sourceEntries={entries}>
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    </MemoryRouter>
  )
  fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
  fireEvent.click(screen.getByRole('button', { name: 'View all' }))
  fireEvent.click(
    within(screen.getByRole('list', { name: 'Conversation sources' })).getByRole('button', {
      name: 'Atlas',
      exact: true,
    })
  )
  expect(screen.getByRole('tab', { name: 'Atlas' })).toHaveAttribute('aria-selected', 'true')
  expect(screen.getByLabelText('Memory content')).toHaveTextContent('Atlas source content.')
  expect(screen.queryByText(/Back to sources/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('tab', { name: 'Sources' }))
  expect(screen.queryByLabelText('Memory content')).not.toBeInTheDocument()
  fireEvent.click(
    within(screen.getByRole('list', { name: 'Conversation sources' })).getByRole('button', {
      name: 'Aurora',
      exact: true,
    })
  )
  expect(screen.getAllByRole('tab')).toHaveLength(3)
  expect(screen.getByRole('tab', { name: 'Aurora' })).toHaveAttribute('aria-selected', 'true')
  fireEvent.click(screen.getByRole('tab', { name: 'Sources' }))
  fireEvent.click(
    within(screen.getByRole('list', { name: 'Conversation sources' })).getByRole('button', {
      name: 'Atlas',
      exact: true,
    })
  )
  expect(screen.getAllByRole('tab')).toHaveLength(3)
  expect(screen.getByRole('tab', { name: 'Atlas' })).toHaveAttribute('aria-selected', 'true')
})
