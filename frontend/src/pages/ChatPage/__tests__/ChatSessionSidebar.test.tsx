import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ChatSessionSidebar } from '../ChatSessionSidebar'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))

describe('ChatSessionSidebar', () => {
  it('loads the session list without fan-out history preview requests', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve(['session-a', 'session-b', 'session-c'])
      }
      if (url === '/agents/session-titles') {
        return Promise.resolve({
          titles: {
            'session-b': 'Budget review',
          },
        })
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    await waitFor(() => {
      expect(screen.getByText('Budget review')).toBeInTheDocument()
    })

    expect(screen.getAllByText('Session session-')).toHaveLength(2)
    expect(apiMocks.customFetch).toHaveBeenCalledWith(
      '/agents/sessions?limit=2000',
      {},
      expect.any(AbortSignal)
    )
    expect(apiMocks.customFetch).toHaveBeenCalledWith(
      '/agents/session-titles',
      {
        method: 'POST',
        body: { session_ids: ['session-a', 'session-b', 'session-c'] },
      },
      expect.any(AbortSignal)
    )
    expect(
      apiMocks.customFetch.mock.calls.some(([url]) => String(url).includes('/history?limit=1'))
    ).toBe(false)
  })
})
