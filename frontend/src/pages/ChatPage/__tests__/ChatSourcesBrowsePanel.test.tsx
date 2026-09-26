import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ChatSourcesBrowsePanel } from '../ChatSourcesBrowsePanel'

vi.mock('../useChatAttachmentImageUrl', () => ({
  useChatAttachmentImageUrl: () => 'blob:attachment-thumbnail',
}))

it('shows page titles, favicons and clickable full addresses in source detail rows', () => {
  render(
    <ChatSourcesBrowsePanel
      entries={[
        { url: 'https://example.com/article', title: 'Actual page title', domain: 'example.com' },
      ]}
    />
  )
  const link = screen.getByRole('link', { name: /Actual page title/ })
  expect(link).toHaveAttribute('href', 'https://example.com/article')
  expect(within(link).getByText('https://example.com/article')).toBeInTheDocument()
  expect(link.querySelector('img')).toHaveAttribute(
    'src',
    'https://www.google.com/s2/favicons?domain=example.com&sz=32'
  )
})

it('shows attachment thumbnails and paths and opens the selected attachment', () => {
  const file = {
    id: 'image',
    name: 'Screenshot.png',
    mediaType: 'image/png',
    relativePath: 'attachments/Screenshot.png',
    sourceId: 'image',
    sha256: 'a'.repeat(64),
    byteLength: 100,
    contentHref: '/attachment',
  }
  const open = vi.fn()
  render(<ChatSourcesBrowsePanel entries={[]} files={[file]} onOpenFile={open} />)
  const button = screen.getByRole('button', { name: 'Screenshot.png' })
  expect(button.querySelector('img')).toHaveAttribute('src', 'blob:attachment-thumbnail')
  expect(screen.getByText(file.relativePath)).toBeInTheDocument()
  expect(screen.getByText('Attached to the conversation')).toBeInTheDocument()
  fireEvent.click(button)
  expect(open).toHaveBeenCalledWith(file)
})
