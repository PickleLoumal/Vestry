import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ArchivedChatsPage } from '../ArchivedChatsPage'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  dismiss: vi.fn(),
  navigate: vi.fn(),
}))

vi.mock('sonner', () => ({
  toast: { success: apiMocks.toastSuccess, error: apiMocks.toastError, dismiss: apiMocks.dismiss },
}))
vi.mock('react-router', () => ({ useNavigate: () => apiMocks.navigate }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'user' } }) }))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

describe('ArchivedChatsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiMocks.customFetch.mockReset()
  })

  it('loads archived chats and restores one to the ordinary active list', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000&archived=true') {
        return Promise.resolve([
          {
            session_id: 'archived-session',
            title: 'Archived retirement plan',
            title_status: 'ready',
            title_source: 'manual',
            archived_at: '2026-07-14T02:00:00Z',
            is_pinned: false,
          },
        ])
      }
      return Promise.resolve({
        session_id: 'archived-session',
        is_pinned: false,
        is_archived: false,
        archived_at: null,
      })
    })

    render(<ArchivedChatsPage />)

    expect(await screen.findByText('Archived retirement plan')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Unarchive Archived retirement plan' }))

    await waitFor(() => {
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/archived-session/organization',
        {
          method: 'PUT',
          body: { is_archived: false },
        }
      )
    })
    expect(screen.queryByText('Archived retirement plan')).not.toBeInTheDocument()
    expect(screen.getByText('No archived chats')).toBeInTheDocument()
    expect(apiMocks.toastSuccess).toHaveBeenCalledWith('Chat restored', expect.any(Object))
    apiMocks.toastSuccess.mock.calls[0][1].cancel.props.onClick()
    expect(apiMocks.navigate).toHaveBeenCalledWith('/chat')
  })
  it('undo cancels deletion, including a later toast close callback', async () => {
    apiMocks.customFetch.mockResolvedValue([{ session_id: 'saved', title: 'Saved chat' }])
    render(<ArchivedChatsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Saved chat' }))
    const options = apiMocks.toastSuccess.mock.calls[0][1]
    expect(apiMocks.toastSuccess.mock.calls[0][0]).toBe('Chat deleted')
    expect(options.cancel.props.children).toBe('Undo')
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
    act(() => options.cancel.props.onClick())
    act(() => options.onAutoClose())
    expect(screen.getByText('Saved chat')).toBeInTheDocument()
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
  })

  it('deletes once after the undo toast closes and restores the row on failure', async () => {
    apiMocks.customFetch.mockImplementation((_url, options) =>
      options?.method === 'DELETE'
        ? Promise.reject(new Error('offline'))
        : Promise.resolve([{ session_id: 'saved', title: 'Saved chat' }])
    )
    render(<ArchivedChatsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Saved chat' }))
    const options = apiMocks.toastSuccess.mock.calls[0][1]
    await act(async () => {
      options.onAutoClose()
      options.onDismiss()
    })
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/sessions/saved', {
      method: 'DELETE',
    })
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Saved chat')).toBeInTheDocument()
    expect(apiMocks.toastError).toHaveBeenCalledWith('Could not delete chat')
  })
  it('undoing restore rearchives the same chat and returns it to the archived list', async () => {
    apiMocks.customFetch.mockImplementation((_url, options) => {
      if (!options?.method) return Promise.resolve([{ session_id: 'saved', title: 'Saved chat' }])
      return Promise.resolve({
        session_id: 'saved',
        is_archived: options.body.is_archived,
        archived_at: options.body.is_archived ? '2026-10-06T01:00:00Z' : null,
      })
    })
    render(<ArchivedChatsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Unarchive Saved chat' }))
    await waitFor(() => expect(apiMocks.toastSuccess).toHaveBeenCalled())
    const options = apiMocks.toastSuccess.mock.calls[0][1]
    expect(options.cancel.props.children).toBe('View')
    expect(options.action.props.children).toBe('Undo')
    await act(async () => options.action.props.onClick())
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/sessions/saved/organization', {
      method: 'PUT',
      body: { is_archived: true },
    })
    expect(screen.getByText('Saved chat')).toBeInTheDocument()
    expect(apiMocks.dismiss).toHaveBeenCalled()
  })
})
