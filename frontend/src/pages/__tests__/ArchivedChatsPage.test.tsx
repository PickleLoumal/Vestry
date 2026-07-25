import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ArchivedChatsPage } from '../ArchivedChatsPage'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

describe('ArchivedChatsPage', () => {
  beforeEach(() => {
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
    fireEvent.click(screen.getByRole('button', { name: 'Restore Archived retirement plan' }))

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
  })
})
