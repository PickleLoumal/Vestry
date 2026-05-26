import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChatSessionSidebar } from '../ChatSessionSidebar'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))

describe('ChatSessionSidebar', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset()
    vi.useRealTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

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
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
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

  it('shows a shimmer block while title generation is pending', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve(['pending-session', 'custom-session'])
      }
      if (url === '/agents/session-titles') {
        return Promise.resolve({
          titles: {
            'custom-session': 'Budget review',
          },
          statuses: {
            'pending-session': { title_status: 'pending', title_source: 'auto' },
            'custom-session': { title_status: 'pending', title_source: 'auto' },
          },
        })
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => {
      expect(screen.getByTestId('session-title-shimmer-pending-session')).toBeInTheDocument()
    })

    expect(screen.queryByText('Generating title…')).not.toBeInTheDocument()
    expect(screen.getByText('Budget review')).toBeInTheDocument()
    expect(screen.queryByText(/^Session pending/)).not.toBeInTheDocument()
  })

  it('searches pending sessions by fallback preview and id instead of pending display text', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve(['pending-alpha'])
      }
      if (url === '/agents/session-titles') {
        return Promise.resolve({
          titles: {},
          statuses: {
            'pending-alpha': { title_status: 'pending', title_source: 'auto' },
          },
        })
      }
      return Promise.resolve([])
    })

    const { rerender } = render(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        searchQuery="Session pending"
      />
    )

    await waitFor(() => {
      expect(screen.getByTestId('session-title-shimmer-pending-alpha')).toBeInTheDocument()
    })

    rerender(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        searchQuery="Generating title"
      />
    )

    expect(screen.getByText('No sessions found')).toBeInTheDocument()

    rerender(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        searchQuery="pending-alpha"
      />
    )

    expect(screen.getByTestId('session-title-shimmer-pending-alpha')).toBeInTheDocument()
  })

  it('refreshes pending session titles without reloading the page', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let titleLookupCount = 0
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve(['pending-alpha'])
      }
      if (url === '/agents/session-titles') {
        titleLookupCount += 1
        if (titleLookupCount === 1) {
          return Promise.resolve({
            titles: {},
            statuses: {
              'pending-alpha': { title_status: 'pending', title_source: 'auto' },
            },
          })
        }
        return Promise.resolve({
          titles: {
            'pending-alpha': 'Portfolio review',
          },
          statuses: {
            'pending-alpha': { title_status: 'ready', title_source: 'auto' },
          },
        })
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => {
      expect(screen.getByTestId('session-title-shimmer-pending-alpha')).toBeInTheDocument()
    })

    await vi.advanceTimersByTimeAsync(2000)

    await waitFor(() => {
      expect(screen.getByText('Portfolio review')).toBeInTheDocument()
    })

    expect(screen.queryByTestId('session-title-shimmer-pending-alpha')).not.toBeInTheDocument()
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(3)
  })
})
