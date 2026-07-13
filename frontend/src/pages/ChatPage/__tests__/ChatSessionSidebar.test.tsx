import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import type { SessionSummary, SessionTitleStatus } from '@/shared/api/generated/model'
import { ChatSessionSidebar } from '../ChatSessionSidebar'

function sessionSummary({
  id,
  title = null,
  status = 'ready',
  source = 'fallback',
  titleUpdatedAt = null,
  lastActivityAt = null,
  proposalKinds = [],
  needsInput = false,
  automationId = null,
  automationName = null,
  automationDeleted = false,
  isProcessing = false,
}: {
  id: string
  title?: string | null
  status?: 'pending' | 'ready' | 'failed'
  source?: 'auto' | 'fallback' | 'manual'
  titleUpdatedAt?: string | null
  lastActivityAt?: string | null
  proposalKinds?: string[]
  needsInput?: boolean
  automationId?: string | null
  automationName?: string | null
  automationDeleted?: boolean
  isProcessing?: boolean
}): SessionSummary {
  return Object.fromEntries([
    ['session_id', id],
    ['title', title],
    ['title_status', status],
    ['title_source', source],
    ['title_error', null],
    ['title_updated_at', titleUpdatedAt],
    ['last_activity_at', lastActivityAt],
    ['proposal_kinds', proposalKinds],
    ['needs_input', needsInput],
    ['source_kind', automationId ? 'automation' : null],
    ['automation_id', automationId],
    ['automation_name', automationName],
    ['automation_deleted', automationDeleted],
    ['is_processing', isProcessing],
  ]) as SessionSummary
}

function titleStatus(status: 'pending' | 'ready'): SessionTitleStatus {
  return Object.fromEntries([
    ['title_status', status],
    ['title_source', 'auto'],
  ]) as SessionTitleStatus
}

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

  it('shows a progress ring only for running sessions', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'running-session', title: 'Active analysis' }),
      sessionSummary({ id: 'idle-session', title: 'Finished analysis' }),
    ])

    render(
      <ChatSessionSidebar
        currentSessionId="idle-session"
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        runningSessionIds={new Set(['running-session'])}
      />
    )

    await waitFor(() => expect(screen.getByText('Active analysis')).toBeInTheDocument())
    expect(screen.getAllByRole('status', { name: 'Session running' })).toHaveLength(1)
  })

  it('shows a progress ring from the persisted session processing state', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-session',
        title: 'Automation run',
        isProcessing: true,
      }),
      sessionSummary({ id: 'finished-session', title: 'Finished run' }),
    ])

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => expect(screen.getByText('Automation run')).toBeInTheDocument())
    expect(screen.getAllByRole('status', { name: 'Session running' })).toHaveLength(1)
  })

  it('loads the session list without fan-out history preview requests', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({ id: 'session-a' }),
          sessionSummary({
            id: 'session-b',
            title: 'Budget review',
            source: 'auto',
          }),
          sessionSummary({ id: 'session-c' }),
        ])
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
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(
      apiMocks.customFetch.mock.calls.some(([url]) => String(url).includes('/history?limit=1'))
    ).toBe(false)
  })

  it('reloads once when the shared session list is invalidated', async () => {
    let requestCount = 0
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url !== '/agents/sessions?limit=2000') return Promise.resolve([])
      requestCount += 1
      return Promise.resolve(
        requestCount === 1
          ? [sessionSummary({ id: 'existing-session', title: 'Existing chat' })]
          : [
              sessionSummary({ id: 'automation-session', title: 'Automation run' }),
              sessionSummary({ id: 'existing-session', title: 'Existing chat' }),
            ]
      )
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => expect(screen.getByText('Existing chat')).toBeInTheDocument())

    invalidateChatSessionList()

    await waitFor(() => expect(screen.getByText('Automation run')).toBeInTheDocument())
    expect(requestCount).toBe(2)
  })

  it('shows Needs approve only for sessions with live pending approval', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'pending-session',
            title: 'Delete saving feature',
            needsInput: true,
          }),
          sessionSummary({
            id: 'settled-session',
            title: 'Finished budget update',
          }),
        ])
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => {
      expect(screen.getByText('Delete saving feature')).toBeInTheDocument()
    })
    expect(screen.getByText('Needs approve')).toHaveClass(
      'border-0',
      'bg-orange-50',
      'text-orange-700'
    )
    expect(screen.getAllByText('Needs approve')).toHaveLength(1)
  })

  it('renders session summaries from the sessions endpoint without title lookup', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-06-06T13:30:00.000Z'))
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'session-a',
            title: 'Buy iPad Mini',
            source: 'auto',
            titleUpdatedAt: '2026-06-06T13:00:00.000Z',
            lastActivityAt: '2026-06-06T13:19:56.268272+00:00',
            proposalKinds: ['goal'],
          }),
          sessionSummary({
            id: 'session-b',
            title: '',
            lastActivityAt: '2026-06-05T13:30:00.000Z',
          }),
        ])
      }
      return Promise.resolve({})
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => {
      expect(screen.getByText('Buy iPad Mini')).toBeInTheDocument()
    })

    expect(screen.getByText('Goal')).toBeInTheDocument()
    expect(screen.getByText('Session session-')).toBeInTheDocument()
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(1)
    expect(apiMocks.customFetch).not.toHaveBeenCalledWith(
      '/agents/session-titles',
      expect.anything(),
      expect.anything()
    )
  })

  it('filters sessions by proposal tag', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'transaction-session',
            title: 'Lunch log',
            proposalKinds: ['transaction_batch'],
          }),
          sessionSummary({
            id: 'goal-session',
            title: 'Goal setup',
            proposalKinds: ['goal'],
          }),
        ])
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        tagFilter="goal"
      />
    )

    await waitFor(() => {
      expect(screen.getByText('Goal setup')).toBeInTheDocument()
    })

    expect(screen.queryByText('Lunch log')).not.toBeInTheDocument()
  })

  it('links live Automation sources and labels deleted definitions', async () => {
    const onAutomationSelect = vi.fn()
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-chat',
        title: 'Morning brief · Attempt 1',
        automationId: 'automation-1',
        automationName: 'Morning brief',
      }),
      sessionSummary({
        id: 'deleted-automation-chat',
        title: 'Archived brief · Attempt 1',
        automationId: 'automation-2',
        automationName: 'Archived brief',
        automationDeleted: true,
      }),
    ])

    render(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        onAutomationSelect={onAutomationSelect}
      />
    )

    await waitFor(() => expect(screen.getByText('Source deleted')).toBeInTheDocument())
    expect(screen.getByText('Morning brief')).toBeInTheDocument()
    expect(screen.queryByText('Morning brief · Attempt 1')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Automation'))

    expect(onAutomationSelect).toHaveBeenCalledWith('automation-1')
  })

  it('shows Automation source and chat tags when an embedded session is hovered', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-chat',
        title: 'Weekly bookkeeping · 2026-06-06 12:00 HKT · Attempt 1',
        lastActivityAt: '2026-06-06T12:00:00.000Z',
        proposalKinds: ['transaction_batch', 'budget_plan'],
        automationId: 'automation-1',
        automationName: 'Weekly close',
      }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const title = await screen.findByText('Weekly bookkeeping')
    expect(
      screen.queryByText('Weekly bookkeeping · 2026-06-06 12:00 HKT · Attempt 1')
    ).not.toBeInTheDocument()
    const row = title.closest('.group')
    expect(row).not.toBeNull()

    fireEvent.pointerEnter(row as HTMLElement)

    expect(await screen.findByRole('tooltip')).toBeInTheDocument()
    expect(screen.getByText('Weekly close')).toBeInTheDocument()
    expect(screen.getByText('Transaction')).toBeInTheDocument()
    expect(screen.getByText('Budget')).toBeInTheDocument()
  })

  it('shows a shimmer block while title generation is pending', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'pending-session',
            status: 'pending',
            source: 'auto',
            lastActivityAt: '2026-06-06T12:00:00.000Z',
          }),
          sessionSummary({
            id: 'custom-session',
            title: 'Budget review',
            status: 'pending',
            source: 'auto',
            lastActivityAt: '2026-06-06T12:00:00.000Z',
          }),
        ])
      }
      if (url === '/agents/session-titles') {
        return Promise.resolve({
          titles: {},
          statuses: {
            'pending-session': titleStatus('pending'),
            'custom-session': titleStatus('pending'),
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

  it('does not show relative time inline beside the session title', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-06-06T12:00:00.000Z'))
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'session-a',
            title: 'Buy iPad Mini',
            source: 'auto',
            titleUpdatedAt: '2026-06-05T12:00:00.000Z',
            lastActivityAt: '2026-06-05T12:00:00.000Z',
          }),
        ])
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => {
      expect(screen.getByText('Buy iPad Mini')).toBeInTheDocument()
    })

    expect(screen.queryByText('1d')).not.toBeInTheDocument()
  })

  it('searches pending sessions by fallback preview and id instead of pending display text', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'pending-alpha',
            status: 'pending',
            source: 'auto',
            lastActivityAt: '2026-06-06T12:00:00.000Z',
          }),
        ])
      }
      if (url === '/agents/session-titles') {
        return Promise.resolve({
          titles: {},
          statuses: {
            'pending-alpha': titleStatus('pending'),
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
        return Promise.resolve([
          sessionSummary({
            id: 'pending-alpha',
            status: 'pending',
            source: 'auto',
            lastActivityAt: '2026-06-06T12:00:00.000Z',
          }),
        ])
      }
      if (url === '/agents/session-titles') {
        titleLookupCount += 1
        if (titleLookupCount === 1) {
          return Promise.resolve({
            titles: {},
            statuses: {
              'pending-alpha': titleStatus('pending'),
            },
          })
        }
        return Promise.resolve({
          titles: {
            'pending-alpha': 'Portfolio review',
          },
          statuses: {
            'pending-alpha': titleStatus('ready'),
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
