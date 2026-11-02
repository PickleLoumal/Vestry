import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { MessagesDetails } from './MessagesActivity'
import type { ToolActivityDetails } from './types'

const imageApi = vi.hoisted(() => ({ blob: vi.fn() }))
vi.mock('@/shared/api/fetcher', () => ({ customFetchBlob: imageApi.blob }))

const details = (output: Record<string, unknown>) =>
  ({ status: 'success', output }) as ToolActivityDetails

describe('Messages result presentation', () => {
  it('uses authenticated attachment verification and keeps an integrity failure out of the image element', async () => {
    imageApi.blob.mockRejectedValue(new Error('Attachment integrity mismatch'))
    const contentHref = '/agents/sessions/session-1/attachments/messages-image-a/content'
    render(
      <MessagesDetails
        toolName="messages_read_image"
        details={details({
          id: 'image-1',
          image: {
            source_id: 'messages-image-a',
            sha256: 'a'.repeat(64),
            byte_length: 20,
            media_type: 'image/png',
            width: 1,
            height: 1,
            content_href: contentHref,
          },
        })}
      />
    )
    await screen.findByRole('alert')
    expect(imageApi.blob).toHaveBeenCalledWith(
      contentHref,
      { sha256: 'a'.repeat(64), byteLength: 20 },
      {},
      expect.any(AbortSignal)
    )
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry image' }))
    await waitFor(() => expect(imageApi.blob).toHaveBeenCalledTimes(2))
  })

  it('uses page-local sender references and preserves message text literally', () => {
    render(
      <MessagesDetails
        toolName="messages_read_messages"
        details={details({
          chats: [{ local_ref: '0', display_name: 'Bank alerts' }],
          senders: [{ local_ref: '0', handle: '#HSBCsecure' }],
          messages: [
            {
              sender: '0',
              chat: '0',
              date: '2026-11-01T12:21:14Z',
              body: '<b>HKD80</b>',
              attachments: [{ id: 'image-1', filename: 'receipt.png' }],
            },
          ],
        })}
      />
    )
    expect(screen.getByText('#HSBCsecure')).toBeInTheDocument()
    expect(screen.getByText('Bank alerts')).toBeInTheDocument()
    expect(screen.getByText('<b>HKD80</b>')).toBeInTheDocument()
    expect(screen.getByText('receipt.png')).toBeInTheDocument()
  })

  it('distinguishes permission-filtered search pages from no matches', () => {
    render(
      <MessagesDetails
        toolName="messages_search_messages"
        details={details({
          messages: [],
          permission_filtered: true,
          permission_filter_message: 'Reading was declined for one conversation.',
          next_cursor: 'next',
        })}
      />
    )
    expect(screen.getByText('Reading was declined for one conversation.')).toBeInTheDocument()
    expect(screen.getByText('More results are available.')).toBeInTheDocument()
    expect(screen.queryByText('No matching messages')).not.toBeInTheDocument()
  })
})
