import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { ToolPermissionState } from '../../types'
import { MessagesPermissionPreview } from './MessagesPermissionPreview'

const api = vi.hoisted(() => ({
  get: vi.fn(async () => ({
    chats: [
      { chat_guid: 'any;-;bank', display_name: 'Bank alerts' },
      { chat_guid: 'any;-;other', display_name: 'Other alerts' },
    ],
  })),
}))
vi.mock('@/lib/userClient', () => ({ userClient: api }))

const request = (
  toolName: string,
  argumentsValue: Record<string, unknown>
): ToolPermissionState => ({
  callId: 'messages-1',
  toolName,
  arguments: argumentsValue,
  status: 'pending',
  decision: 'ask',
  reason: 'Review access for the selected conversation.',
})

describe('Messages approval', () => {
  it.each(['messages_read_messages', 'messages_read_image'])(
    'allows an explicit tool prompt when %s already has chat access',
    async (toolName) => {
      api.get.mockResolvedValueOnce({ chats: [] })
      const onDecision = vi.fn()
      render(<MessagesPermissionPreview permission={request(toolName, {})} onDecision={onDecision} />)
      await waitFor(() => expect(screen.getByRole('button', { name: 'Allow once' })).toBeEnabled())
      fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
      await waitFor(() => expect(onDecision).toHaveBeenCalledWith('messages-1', true, {
        mode: 'once', read_chat_guids: '[]',
      }))
    }
  )

  it('requires an edited recipient list to satisfy the original send contract', async () => {
    const onDecision = vi.fn()
    render(
      <MessagesPermissionPreview
        permission={request('messages_send_message', {
          text: 'Draft',
          recipients: ['+85211112222'],
        })}
        onDecision={onDecision}
      />
    )
    fireEvent.change(screen.getByRole('textbox', { name: 'Message recipients' }), {
      target: {
        value: Array.from({ length: 21 }, (_, index) => `+852${10000000 + index}`).join(','),
      },
    })
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at most 20 recipients.')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    fireEvent.change(screen.getByRole('textbox', { name: 'Message recipients' }), {
      target: { value: '+85233334444' },
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() =>
      expect(onDecision).toHaveBeenCalledWith('messages-1', true, {
        mode: 'once',
        text: 'Draft',
        attachments: '[]',
        recipients: '["+85233334444"]',
      })
    )
  })

  it('allows a metadata-only global prompt without sending body-read scope fields', async () => {
    api.get.mockResolvedValueOnce({ chats: [] })
    const onDecision = vi.fn()
    render(
      <MessagesPermissionPreview
        permission={request('messages_count_message_activity', {})}
        onDecision={onDecision}
      />
    )
    await waitFor(() => expect(screen.getByRole('button', { name: 'Allow once' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    await waitFor(() =>
      expect(onDecision).toHaveBeenCalledWith('messages-1', true, { mode: 'once' })
    )
  })

  it('submits only the reviewed text, recipients, attachment selection and persistence choice', async () => {
    const onDecision = vi.fn()
    render(
      <MessagesPermissionPreview
        permission={request('messages_send_message', {
          text: 'Draft',
          recipients: ['+85211112222'],
          attachments: ['/data/receipt.pdf', '/data/other.pdf'],
        })}
        onDecision={onDecision}
      />
    )
    fireEvent.change(screen.getByRole('textbox', { name: 'Message text' }), {
      target: { value: 'Reviewed message' },
    })
    fireEvent.change(screen.getByRole('textbox', { name: 'Message recipients' }), {
      target: { value: ' +85233334444, +85255556666 ' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Remove attachment other.pdf' }))
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() =>
      expect(onDecision).toHaveBeenCalledWith('messages-1', true, {
        mode: 'alwaysAllow',
        text: 'Reviewed message',
        recipients: '["+85233334444","+85255556666"]',
        attachments: '["/data/receipt.pdf"]',
      })
    )
  })

  it('keeps an existing-chat send bound to its original chat instead of inventing recipients', async () => {
    const onDecision = vi.fn()
    render(
      <MessagesPermissionPreview
        permission={request('messages_send_message', {
          chat_guid: 'any;-;#HSBCsecure',
          text: 'Reviewed',
        })}
        onDecision={onDecision}
      />
    )
    expect(screen.queryByRole('textbox', { name: 'Message recipients' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() =>
      expect(onDecision).toHaveBeenCalledWith('messages-1', true, {
        mode: 'once',
        text: 'Reviewed',
        attachments: '[]',
      })
    )
  })

  it('submits a selected read subset and keeps failed approval available for a new decision', async () => {
    const onDecision = vi
      .fn()
      .mockRejectedValueOnce(new Error('Connection lost'))
      .mockResolvedValue(undefined)
    render(
      <MessagesPermissionPreview
        permission={request('messages_read_messages', { chat_guid: 'any;-;bank' })}
        onDecision={onDecision}
      />
    )
    await waitFor(() => expect(screen.getByRole('button', { name: 'Allow once' })).toBeEnabled())
    fireEvent.click(screen.getByRole('checkbox', { name: 'Read Other alerts' }))
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    await screen.findByRole('alert')
    expect(screen.getByRole('alert')).toHaveTextContent('Connection lost')
    expect(onDecision).toHaveBeenNthCalledWith(1, 'messages-1', true, {
      mode: 'once',
      read_chat_guids: '["any;-;bank"]',
    })
    fireEvent.click(screen.getByRole('button', { name: 'Decline' }))
    await waitFor(() => expect(onDecision).toHaveBeenLastCalledWith('messages-1', false, undefined))
  })

  it('does not approve an unknown read scope when its preview cannot be loaded', async () => {
    api.get.mockRejectedValueOnce(new Error('Scope unavailable'))
    const onDecision = vi.fn()
    render(
      <MessagesPermissionPreview
        permission={request('messages_read_messages', { chat_guid: 'any;-;bank' })}
        onDecision={onDecision}
      />
    )
    await screen.findByRole('alert')
    expect(screen.getByRole('button', { name: 'Allow once' })).toBeDisabled()
    expect(onDecision).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Allow once' })).toBeEnabled())
  })
})
