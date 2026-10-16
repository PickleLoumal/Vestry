import { toastIcons } from '@/components/ui/toast-icons'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  render as renderView,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import { Profiler } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import type { SessionSummary, SessionTitleStatus } from '@/shared/api/generated/model'
import { setActiveProfileTimezone } from '@/shared/profileTimezone'
import { CHAT_SESSION_TAG_FILTERS, ChatSessionSidebar } from '../ChatSessionSidebar'
import { ChatTranscriptStore } from '../chatTranscriptStore'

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
  isUnread = false,
  isPinned = false,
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
  isUnread?: boolean
  isPinned?: boolean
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
    ['is_unread', isUnread],
    ['is_pinned', isPinned],
    ['archived_at', null],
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
const toastMocks = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), dismiss: vi.fn() }))
vi.mock('sonner', () => ({ toast: toastMocks }))
const chatStreamMocks = vi.hoisted(() => ({
  current: null as { store: ChatTranscriptStore } | null,
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))
vi.mock('@/components/chat/ChatStreamProvider', () => ({
  useOptionalChatStream: () => chatStreamMocks.current,
}))

const authMocks = vi.hoisted(() => ({ current: { me: { id: 'user-a' } } }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => authMocks.current }))
let queryClient: QueryClient
function render(ui: ReactElement) {
  return renderView(ui, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  })
}

describe('ChatSessionSidebar', () => {
  beforeEach(() => {
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    authMocks.current = { me: { id: 'user-a' } }
    apiMocks.customFetch.mockReset()
    toastMocks.success.mockReset().mockReturnValue('archive-toast')
    toastMocks.error.mockReset()
    toastMocks.dismiss.mockReset()
    chatStreamMocks.current = null
    setActiveProfileTimezone('Asia/Hong_Kong')
    window.localStorage.clear()
    window.sessionStorage.clear()
    vi.useRealTimers()
  })

  afterEach(() => {
    queryClient.clear()
    vi.useRealTimers()
    vi.restoreAllMocks()
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('renders resident rows immediately on settings return while still refreshing from the server', async () => {
    let resolveRefresh!: (rows: SessionSummary[]) => void
    apiMocks.customFetch
      .mockResolvedValueOnce([
        sessionSummary({
          id: 'resident',
          title: 'Resident chat',
          lastActivityAt: '2026-10-12T10:00:00Z',
        }),
      ])
      .mockImplementationOnce(
        () =>
          new Promise<SessionSummary[]>((resolve) => {
            resolveRefresh = resolve
          })
      )
    const props = {
      currentSessionId: 'resident',
      preferenceScope: 'user-a',
      onSessionSelect: vi.fn(),
      onNewSession: vi.fn(),
    }
    const first = render(<ChatSessionSidebar {...props} />)
    expect(await screen.findByText('Resident chat')).toBeInTheDocument()
    const scroll = first.container.querySelector<HTMLElement>('[data-sidebar-chat-scroll]')!
    scroll.scrollTop = 48
    fireEvent.scroll(scroll)
    first.unmount()

    const returned = render(<ChatSessionSidebar {...props} />)
    expect(screen.getByText('Resident chat')).toBeInTheDocument()
    expect(returned.container.querySelectorAll('.animate-pulse')).toHaveLength(0)
    expect(
      returned.container.querySelector<HTMLElement>('[data-sidebar-chat-scroll]')?.scrollTop
    ).toBe(48)
    expect(apiMocks.customFetch).toHaveBeenCalledTimes(2)
    await act(async () => {
      resolveRefresh([sessionSummary({ id: 'resident', title: 'Updated chat' })])
    })
    expect(await screen.findByText('Updated chat')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Resident chat')).not.toBeInTheDocument())
  })

  it('retains cached rows on a failed return refresh without replacing them with a loading or empty state', async () => {
    apiMocks.customFetch
      .mockResolvedValueOnce([sessionSummary({ id: 'resident', title: 'Resident chat' })])
      .mockRejectedValueOnce(new Error('temporarily offline'))
    const props = { currentSessionId: 'resident', onSessionSelect: vi.fn(), onNewSession: vi.fn() }
    const first = render(<ChatSessionSidebar {...props} />)
    expect(await screen.findByText('Resident chat')).toBeInTheDocument()
    first.unmount()
    const returned = render(<ChatSessionSidebar {...props} />)
    expect(screen.getByText('Resident chat')).toBeInTheDocument()
    await waitFor(() => expect(queryClient.getQueryCache().getAll()[0]?.state.status).toBe('error'))
    expect(screen.getByText('Resident chat')).toBeInTheDocument()
    expect(screen.queryByText('No sessions found')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(returned.container.querySelectorAll('.animate-pulse')).toHaveLength(0)
  })

  it('does not show or publish another actor’s rows when an old refresh resolves after a scope change', async () => {
    let resolveOld!: (rows: SessionSummary[]) => void
    apiMocks.customFetch
      .mockResolvedValueOnce([sessionSummary({ id: 'actor-a', title: 'Actor A chat' })])
      .mockImplementationOnce(
        () =>
          new Promise<SessionSummary[]>((resolve) => {
            resolveOld = resolve
          })
      )
      .mockResolvedValueOnce([sessionSummary({ id: 'actor-b', title: 'Actor B chat' })])
    const props = { currentSessionId: '', onSessionSelect: vi.fn(), onNewSession: vi.fn() }
    const view = render(<ChatSessionSidebar key={authMocks.current.me.id} {...props} />)
    expect(await screen.findByText('Actor A chat')).toBeInTheDocument()
    invalidateChatSessionList()
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(2))
    const signal = apiMocks.customFetch.mock.calls[1][2] as AbortSignal
    authMocks.current = { me: { id: 'user-b' } }
    // UserDataCacheBoundary keys this subtree by actor in the actual app.
    view.rerender(<ChatSessionSidebar key={authMocks.current.me.id} {...props} />)
    expect(screen.queryByText('Actor A chat')).not.toBeInTheDocument()
    expect(await screen.findByText('Actor B chat')).toBeInTheDocument()
    expect(signal.aborted).toBe(true)
    await act(async () => {
      resolveOld([sessionSummary({ id: 'late-a', title: 'Late actor A chat' })])
    })
    expect(screen.queryByText('Late actor A chat')).not.toBeInTheDocument()
    expect(screen.getByText('Actor B chat')).toBeInTheDocument()
  })

  it('distinguishes a failed history load from an empty history and allows retry', async () => {
    apiMocks.customFetch
      .mockRejectedValueOnce(new Error('session history unavailable'))
      .mockResolvedValueOnce([sessionSummary({ id: 'recovered-session', title: 'Recovered chat' })])

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    expect(await screen.findByText('Chat history is temporarily unavailable.')).toBeInTheDocument()
    expect(screen.queryByText('No sessions found')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Retry loading chat history' }))

    expect(await screen.findByText('Recovered chat')).toBeInTheDocument()
    expect(screen.queryByText('Chat history is temporarily unavailable.')).not.toBeInTheDocument()
  })

  it.each(['retry', 'invalidation'] as const)(
    'preserves the original pending UI while a failed cold load is retried via %s',
    async (trigger) => {
      let resolveRetry!: (rows: SessionSummary[]) => void
      apiMocks.customFetch
        .mockRejectedValueOnce(new Error('session history unavailable'))
        .mockImplementationOnce(
          () =>
            new Promise<SessionSummary[]>((resolve) => {
              resolveRetry = resolve
            })
        )
      const view = render(
        <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
      )
      expect(await screen.findByRole('alert')).toBeInTheDocument()
      if (trigger === 'retry') {
        fireEvent.click(screen.getByRole('button', { name: 'Retry loading chat history' }))
      } else {
        invalidateChatSessionList()
      }
      await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(2))
      if (trigger === 'retry') {
        await waitFor(() =>
          expect(view.container.querySelectorAll('.animate-pulse')).toHaveLength(5)
        )
        expect(screen.queryByText('No sessions found')).not.toBeInTheDocument()
      } else {
        expect(await screen.findByText('No sessions found')).toBeInTheDocument()
        expect(view.container.querySelectorAll('.animate-pulse')).toHaveLength(0)
      }
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      await act(async () =>
        resolveRetry([sessionSummary({ id: 'recovered', title: 'Recovered chat' })])
      )
      expect(await screen.findByText('Recovered chat')).toBeInTheDocument()
    }
  )

  it('clears an empty-list refresh error while its next refresh is pending', async () => {
    let resolveRefresh!: (rows: SessionSummary[]) => void
    apiMocks.customFetch
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new Error('refresh failed'))
      .mockImplementationOnce(
        () =>
          new Promise<SessionSummary[]>((resolve) => {
            resolveRefresh = resolve
          })
      )
    const view = render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )
    expect(await screen.findByText('No sessions found')).toBeInTheDocument()
    invalidateChatSessionList()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    invalidateChatSessionList()
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledTimes(3))
    expect(await screen.findByText('No sessions found')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(view.container.querySelectorAll('.animate-pulse')).toHaveLength(0)
    await act(async () => resolveRefresh([]))
  })

  it('renders pinned chats once in a dedicated section above ordinary chats', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'ordinary-session', title: 'Ordinary plan' }),
      sessionSummary({ id: 'pinned-session', title: 'Priority plan', isPinned: true }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        ordinaryHeader={<div>Chats</div>}
      />
    )

    const pinnedHeading = await screen.findByText('Pinned')
    const pinnedTitle = screen.getByText('Priority plan')
    const chatsHeading = screen.getByText('Chats')
    const ordinaryTitle = screen.getByText('Ordinary plan')

    expect(screen.getAllByText('Priority plan')).toHaveLength(1)
    expect(pinnedHeading.compareDocumentPosition(pinnedTitle)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    )
    expect(pinnedTitle.compareDocumentPosition(chatsHeading)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(chatsHeading.compareDocumentPosition(ordinaryTitle)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING
    )
    expect(pinnedTitle.closest('button')).toHaveClass('px-2.5')
    expect(pinnedTitle.closest('button')).not.toHaveClass('pl-8')
  })

  it('shows at most five chats per group until that group is expanded', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
    })
    vi.setSystemTime(new Date('2026-07-14T12:00:00.000Z'))
    apiMocks.customFetch.mockResolvedValue([
      ...Array.from({ length: 6 }, (_, index) =>
        sessionSummary({
          id: `pinned-${index + 1}`,
          title: `Pinned chat ${index + 1}`,
          lastActivityAt: '2026-07-14T10:00:00.000Z',
          isPinned: true,
        })
      ),
      ...Array.from({ length: 6 }, (_, index) =>
        sessionSummary({
          id: `today-${index + 1}`,
          title: `Today chat ${index + 1}`,
          lastActivityAt: '2026-07-14T09:00:00.000Z',
        })
      ),
      ...Array.from({ length: 6 }, (_, index) =>
        sessionSummary({
          id: `yesterday-${index + 1}`,
          title: `Yesterday chat ${index + 1}`,
          lastActivityAt: '2026-07-13T06:00:00.000Z',
        })
      ),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    await waitFor(() => expect(screen.getByText('Today chat 5')).toBeInTheDocument())
    expect(screen.queryByText('Pinned chat 6')).not.toBeInTheDocument()
    expect(screen.queryByText('Today chat 6')).not.toBeInTheDocument()
    expect(screen.queryByText('Yesterday chat 6')).not.toBeInTheDocument()
    expect(screen.getAllByText('Show 1 more')).toHaveLength(3)

    fireEvent.click(screen.getByRole('button', { name: 'Show more chats in Today' }))

    expect(screen.getByText('Today chat 6')).toBeInTheDocument()
    expect(screen.queryByText('Pinned chat 6')).not.toBeInTheDocument()
    expect(screen.queryByText('Yesterday chat 6')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Show more chats in Today' })
    ).not.toBeInTheDocument()
    expect(screen.getAllByText('Show 1 more')).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: 'Show fewer chats in Today' }))
    expect(screen.queryByRole('button', { name: 'Today chat 6' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Today chat 6')).not.toBeInTheDocument())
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

  it('retains unread status until the server confirms the rendered chat', async () => {
    const onSessionSelect = vi.fn()
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'unread-session', title: 'Unread result', isUnread: true }),
      sessionSummary({ id: 'active-session', title: 'Open result', isUnread: true }),
      sessionSummary({ id: 'read-session', title: 'Read result' }),
    ])

    render(
      <ChatSessionSidebar
        currentSessionId="active-session"
        onSessionSelect={onSessionSelect}
        onNewSession={vi.fn()}
      />
    )

    await waitFor(() => expect(screen.getByText('Unread result')).toBeInTheDocument())
    expect(screen.getAllByRole('status', { name: 'Unread session' })).toHaveLength(2)

    fireEvent.click(screen.getByText('Unread result'))

    expect(onSessionSelect).toHaveBeenCalledWith('unread-session')
    expect(screen.getAllByRole('status', { name: 'Unread session' })).toHaveLength(2)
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

  it('lets a hydrated resident transcript clear stale persisted processing state', async () => {
    const residentStore = new ChatTranscriptStore()
    residentStore.reset('finished-session')
    chatStreamMocks.current = { store: residentStore }
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'finished-session',
        title: 'Finished analysis',
        isProcessing: true,
      }),
    ])

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    await waitFor(() => expect(screen.getByText('Finished analysis')).toBeInTheDocument())
    expect(screen.queryByRole('status', { name: 'Session running' })).not.toBeInTheDocument()
  })

  it('renames a session in place without rendering a boxed form input', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([sessionSummary({ id: 'rename-session', title: 'Original title' })])
      }
      return Promise.resolve({})
    })

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const originalTitle = await screen.findByText('Original title')
    fireEvent.contextMenu(originalTitle, { clientX: 48, clientY: 72 })
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }))

    const input = screen.getByRole('textbox', { name: 'Session name' })
    expect(input).toHaveValue('Original title')
    expect(input).toHaveFocus()
    expect(input).toHaveProperty('selectionStart', 0)
    expect(input).toHaveProperty('selectionEnd', 'Original title'.length)
    expect(input).toHaveClass('border-0', 'bg-transparent', 'p-0', 'text-[13px]', 'focus:ring-0')

    fireEvent.change(input, { target: { value: 'Renamed inline' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => {
      expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/sessions/rename-session', {
        method: 'PATCH',
        body: { title: 'Renamed inline' },
      })
    })
    expect(await screen.findByText('Renamed inline')).toBeInTheDocument()
  })

  it.each([false, true])(
    'isolates a rename finishing after unmount from cleared or replacement owner (remount: %s)',
    async (remount) => {
      let finishRename!: (value: object) => void
      apiMocks.customFetch.mockImplementation((url: string) => {
        if (url === '/agents/sessions?limit=2000') {
          return Promise.resolve([
            sessionSummary({ id: 'rename-session', title: 'Private original' }),
          ])
        }
        if (url.includes('/history')) return Promise.resolve([])
        return new Promise<object>((resolve) => {
          finishRename = resolve
        })
      })
      const view = render(
        <ChatSessionSidebar
          variant="embedded"
          currentSessionId=""
          onSessionSelect={vi.fn()}
          onNewSession={vi.fn()}
        />
      )
      fireEvent.contextMenu(await screen.findByText('Private original'), {
        clientX: 48,
        clientY: 72,
      })
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }))
      const input = screen.getByRole('textbox', { name: 'Session name' })
      fireEvent.change(input, { target: { value: 'Private renamed' } })
      fireEvent.keyDown(input, { key: 'Enter' })
      await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/rename-session',
        expect.objectContaining({ method: 'PATCH', body: { title: 'Private renamed' } })
      ))
      view.unmount()
      await queryClient.cancelQueries()
      queryClient.clear()
      let finishReturn!: (rows: SessionSummary[]) => void
      let returnSignal: AbortSignal | undefined
      if (remount) {
        apiMocks.customFetch.mockImplementationOnce(
          (_url: string, _options: unknown, signal: AbortSignal) => {
            returnSignal = signal
            return new Promise<SessionSummary[]>((resolve) => {
              finishReturn = resolve
            })
          }
        )
        render(
          <ChatSessionSidebar
            currentSessionId=""
            onSessionSelect={vi.fn()}
            onNewSession={vi.fn()}
          />
        )
        await waitFor(() => expect(returnSignal).toBeDefined())
      }
      await act(async () => {
        finishRename({})
      })
      if (remount) {
        expect(returnSignal?.aborted).toBe(false)
        await act(async () =>
          finishReturn([sessionSummary({ id: 'returned', title: 'Authoritative returned chat' })])
        )
        expect(await screen.findByText('Authoritative returned chat')).toBeInTheDocument()
      } else {
        expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
      }
    }
  )

  it('cancels an inline rename when the user clicks outside the input', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'cancel-rename-session', title: 'Keep this title' }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const originalTitle = await screen.findByText('Keep this title')
    fireEvent.contextMenu(originalTitle, { clientX: 48, clientY: 72 })
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Session name' }), {
      target: { value: 'Discard this draft' },
    })

    fireEvent.pointerDown(document.body)

    expect(screen.queryByRole('textbox', { name: 'Session name' })).not.toBeInTheDocument()
    expect(screen.getByText('Keep this title')).toBeInTheDocument()
    expect(apiMocks.customFetch).not.toHaveBeenCalledWith(
      '/agents/sessions/cancel-rename-session',
      expect.objectContaining({ method: 'PATCH' })
    )
  })

  it('opens session actions on right click and starts an inline rename', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'context-session', title: 'Planning chat' }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const title = await screen.findByText('Planning chat')
    fireEvent.contextMenu(title, { clientX: 48, clientY: 72 })

    expect(await screen.findByRole('menu')).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Open chat' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('menuitem', { name: 'Rename' }))

    const input = await screen.findByRole('textbox', { name: 'Session name' })
    expect(input).toHaveValue('Planning chat')
    expect(input).toHaveFocus()
  })

  it('archives a chat without destructive confirmation and removes it from the active list', async () => {
    const onSessionArchived = vi.fn()
    const onSessionSelect = vi.fn()
    const confirmSpy = vi.spyOn(window, 'confirm')
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({ id: 'archive-session', title: 'Archive this plan' }),
        ])
      }
      return Promise.resolve({
        session_id: 'archive-session',
        is_pinned: false,
        is_archived: true,
        archived_at: '2026-07-14T02:00:00Z',
      })
    })

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId="archive-session"
        onSessionSelect={onSessionSelect}
        onNewSession={vi.fn()}
        onSessionArchived={onSessionArchived}
      />
    )

    await screen.findByText('Archive this plan')
    fireEvent.click(screen.getByRole('button', { name: 'Archive session' }))

    await waitFor(() => {
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/archive-session/organization',
        {
          method: 'PUT',
          body: { is_archived: true },
        }
      )
    })
    expect(onSessionArchived).toHaveBeenCalledWith('archive-session')
    expect(confirmSpy).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Archive this plan' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Archive this plan')).not.toBeInTheDocument())
    expect(toastMocks.success).toHaveBeenCalledWith(
      'Chat archived',
      expect.objectContaining({ duration: 5_000 })
    )
    const options = toastMocks.success.mock.calls[0][1]
    expect(options.description).toBeUndefined()
    render(
      <>
        {options.cancel}
        {options.action}
      </>
    )
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    expect(onSessionSelect).toHaveBeenCalledWith('archive-session')
    expect(toastMocks.dismiss).toHaveBeenCalledWith('archive-toast')
    expect(
      apiMocks.customFetch.mock.calls.filter(([, options]) => options?.method === 'PUT')
    ).toHaveLength(1)
  })

  it.each([false, true])(
    'handles archive undo after the originating sidebar unmounts (failure: %s)',
    async (fails) => {
      let archived = false
      let finishRestore!: () => void
      const restored = sessionSummary({
        id: 'undo-session',
        title: 'Undo this archive',
        isPinned: true,
      })
      apiMocks.customFetch.mockImplementation(
        (url: string, options?: { body?: { is_archived: boolean } }) => {
          if (url === '/agents/sessions?limit=2000')
            return Promise.resolve(archived ? [] : [restored])
          if (options?.body?.is_archived === false) {
            return new Promise((resolve, reject) => {
              finishRestore = () => {
                if (fails) return reject(new Error('Restore unavailable'))
                archived = false
                resolve({
                  session_id: 'undo-session',
                  is_pinned: true,
                  is_archived: false,
                  archived_at: null,
                })
              }
            })
          }
          archived = true
          return Promise.resolve({ session_id: 'undo-session', is_pinned: true, is_archived: true })
        }
      )
      const sidebar = render(
        <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
      )
      fireEvent.contextMenu(await screen.findByText('Undo this archive'))
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Archive' }))
      await waitFor(() =>
        expect(toastMocks.success).toHaveBeenCalledWith('Chat archived', expect.anything())
      )
      const options = toastMocks.success.mock.calls[0][1]
      sidebar.unmount()
      render(
        <>
          <ChatSessionSidebar
            currentSessionId=""
            onSessionSelect={vi.fn()}
            onNewSession={vi.fn()}
          />
          {options.action}
        </>
      )
      await screen.findByText('No sessions found')
      fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
      fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
      expect(
        apiMocks.customFetch.mock.calls.filter(
          ([, options]) => options?.body?.is_archived === false
        )
      ).toHaveLength(1)
      await act(async () => finishRestore())
      if (fails) {
        expect(toastMocks.error).toHaveBeenCalledWith('Could not restore chat', {
          description: 'Restore unavailable',
        })
        expect(screen.queryByText('Undo this archive')).not.toBeInTheDocument()
        expect(toastMocks.success).not.toHaveBeenCalledWith('Chat restored', {
          icon: toastIcons.restore,
        })
      } else {
        expect(await screen.findByText('Undo this archive')).toBeInTheDocument()
        expect(screen.getByText('Pinned')).toBeInTheDocument()
        expect(toastMocks.success).toHaveBeenCalledWith('Chat restored', {
          icon: toastIcons.restore,
        })
      }
    }
  )

  it.each(['pin', 'archive'] as const)(
    'keeps a chat available until %s succeeds and restores keyboard focus',
    async (action) => {
      let complete!: (response: unknown) => void
      apiMocks.customFetch.mockImplementation((url: string) => {
        if (url === '/agents/sessions?limit=2000')
          return Promise.resolve([
            sessionSummary({ id: 'focus-target', title: 'Focus target' }),
            sessionSummary({ id: 'focus-neighbor', title: 'Focus neighbor' }),
          ])
        return new Promise((resolve) => {
          complete = resolve
        })
      })
      render(
        <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
      )
      const target = await screen.findByRole('button', { name: 'Focus target' })
      act(() => target.focus())
      fireEvent.click(
        within(target.closest('.sidebar-row') as HTMLElement).getByRole('button', {
          name: action === 'pin' ? 'Pin session' : 'Archive session',
        })
      )
      expect(target).toHaveFocus()
      expect(target.closest('[inert]')).toBeNull()
      await act(async () =>
        complete({
          session_id: 'focus-target',
          is_pinned: action === 'pin',
          is_archived: action === 'archive',
        })
      )
      await waitFor(() =>
        expect(
          screen.getByRole('button', { name: action === 'pin' ? 'Focus target' : 'Focus neighbor' })
        ).toHaveFocus()
      )
    }
  )

  it('keeps a chat visible and focused when archiving fails', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    apiMocks.customFetch
      .mockResolvedValueOnce([sessionSummary({ id: 'failure-target', title: 'Retained chat' })])
      .mockRejectedValueOnce(new Error('Archive unavailable'))
    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )
    const target = await screen.findByRole('button', { name: 'Retained chat' })
    act(() => target.focus())
    fireEvent.click(screen.getByRole('button', { name: 'Archive session' }))
    await waitFor(() =>
      expect(toastMocks.error).toHaveBeenCalledWith('Could not archive chat', expect.anything())
    )
    expect(target).toHaveFocus()
    expect(target.closest('[inert]')).toBeNull()
    expect(screen.getByRole('button', { name: 'Retained chat' })).toBe(target)
    log.mockRestore()
  })

  it('keeps long title scrolling independent of the single hover preview and dismisses on scroll', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => 100)
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(() => 240)
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'long-title', title: 'A complete longer title to read' }),
    ])
    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )
    const button = await screen.findByRole('button', { name: 'A complete longer title to read' })
    fireEvent.pointerEnter(button.closest('.sidebar-row') as HTMLElement)
    act(() => vi.advanceTimersByTime(200))
    expect(screen.getAllByRole('tooltip')).toHaveLength(1)
    expect(button.querySelector('.sidebar-title')).toHaveAttribute('data-marquee-enabled', 'true')
    act(() => button.focus())
    expect(
      within(screen.getByRole('tooltip')).getByText('A complete longer title to read')
    ).toBeInTheDocument()
    fireEvent.scroll(button.closest('[data-sidebar-chat-scroll]') as HTMLElement)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })

  it('pins a chat from the hover action without opening the chat', async () => {
    const onSessionSelect = vi.fn()
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({
            id: 'inline-pin-session',
            title: 'Pin inline',
            automationId: 'automation-1',
            automationName: 'Daily monitor',
          }),
        ])
      }
      return Promise.resolve({
        session_id: 'inline-pin-session',
        is_pinned: true,
        is_archived: false,
        archived_at: null,
      })
    })

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={onSessionSelect}
        onNewSession={vi.fn()}
      />
    )

    await screen.findByText('Pin inline')
    const sessionButton = screen.getByRole('button', { name: /Pin inline/ })
    expect(sessionButton).not.toHaveClass('group-hover:pr-[68px]')
    expect(screen.getByRole('img', { name: 'Automation session' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'More session actions' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Pin session' }))

    await waitFor(() => {
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/inline-pin-session/organization',
        {
          method: 'PUT',
          body: { is_pinned: true },
        }
      )
    })
    expect(screen.getByText('Pinned')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Unpin session' })).toBeInTheDocument()
    expect(onSessionSelect).not.toHaveBeenCalled()
  })

  it('shows loading only on the affected chat controls and keeps navigation usable', async () => {
    let complete!: (value: unknown) => void
    const onSessionSelect = vi.fn()
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') return Promise.resolve([
        sessionSummary({ id: 'pending-pin', title: 'Pin pending' }),
        sessionSummary({ id: 'other-pin', title: 'Other chat' }),
      ])
      return new Promise((resolve) => { complete = resolve })
    })
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={onSessionSelect} onNewSession={vi.fn()} />)
    const destination = await screen.findByRole('button', { name: 'Pin pending' })
    const row = destination.closest('.sidebar-row') as HTMLElement
    const pin = within(row).getByRole('button', { name: 'Pin session' })
    fireEvent.click(pin)
    expect(pin).toBeDisabled()
    expect(pin).toHaveAttribute('aria-busy', 'true')
    expect(within(row).getByLabelText('Updating pinned chat')).toBeInTheDocument()
    fireEvent.click(pin)
    expect(apiMocks.customFetch.mock.calls.filter(([url]) => String(url).endsWith('/organization'))).toHaveLength(1)
    const other = screen.getByRole('button', { name: 'Other chat' }).closest('.sidebar-row') as HTMLElement
    expect(within(other).getByRole('button', { name: 'Pin session' })).toBeEnabled()
    fireEvent.click(destination)
    expect(onSessionSelect).toHaveBeenCalledWith('pending-pin')
    await act(async () => complete({ session_id: 'pending-pin', is_pinned: true, is_archived: false, archived_at: null }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Unpin session' })).toBeEnabled())
    await waitFor(() => expect(screen.queryByLabelText('Updating pinned chat')).not.toBeInTheDocument())
  })

  it('reports a pin failure through the existing toast and allows retry without moving the row', async () => {
    let rejectPin!: (error: Error) => void
    let organizationCalls = 0
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') return Promise.resolve([sessionSummary({ id: 'failed-pin', title: 'Keep this chat' })])
      if (++organizationCalls === 1) return new Promise((_resolve, reject) => { rejectPin = reject })
      return Promise.resolve({ session_id: 'failed-pin', is_pinned: true, is_archived: false, archived_at: null })
    })
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    await screen.findByRole('button', { name: 'Keep this chat' })
    fireEvent.click(screen.getByRole('button', { name: 'Pin session' }))
    await act(async () => rejectPin(new Error('Offline')))
    expect(toastMocks.error).toHaveBeenCalledWith('Could not update pinned chat', { description: 'Offline' })
    expect(screen.getByRole('button', { name: 'Keep this chat' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Unpin session' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pin session' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Pin session' }))
    await screen.findByRole('button', { name: 'Unpin session' })
    expect(organizationCalls).toBe(2)
    errors.mockRestore()
  })

  it('completes native-menu pinning through the existing organization request', async () => {
    let complete!: (value: unknown) => void
    Object.defineProperty(window, 'vestryDesktop', { configurable: true, value: {
      showSessionContextMenu: vi.fn().mockResolvedValue('pin'),
    } })
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') return Promise.resolve([sessionSummary({ id: 'native-pending', title: 'Native pending' })])
      return new Promise((resolve) => { complete = resolve })
    })
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    fireEvent.contextMenu(await screen.findByRole('button', { name: 'Native pending' }))
    await waitFor(() => expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/sessions/native-pending/organization', { method: 'PUT', body: { is_pinned: true } }))
    expect(screen.getByRole('button', { name: 'Native pending' })).toBeEnabled()
    await act(async () => complete({ session_id: 'native-pending', is_pinned: true, is_archived: false, archived_at: null }))
    await screen.findByRole('button', { name: 'Unpin session' })
  })

  it('dismisses hover-only session UI while the context menu is open', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'hover-context-session',
        title: 'Scheduled planning',
        automationId: 'automation-1',
        automationName: 'Weekly planner',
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

    const title = await screen.findByText('Scheduled planning')
    const row = title.closest('.group')
    expect(row).not.toBeNull()

    fireEvent.pointerEnter(row as HTMLElement)
    expect(await screen.findByRole('tooltip')).toBeInTheDocument()

    fireEvent.contextMenu(title, { clientX: 48, clientY: 72 })

    expect(await screen.findByRole('menu')).toBeInTheDocument()
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Pin session' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive session' })).not.toBeInTheDocument()
  })

  it.each(['resident', 'history'] as const)(
    'previews a %s answer containing a proposal without resolving approval cards',
    async (source) => {
      const sessionId = 'proposal-preview-session'
      const answer = attributedAnswerFixture('Your changes are ready to review.')
      answer.document.blocks.unshift({
        type: 'proposal_ref',
        block_id: 'proposal-block',
        group_id: 'grp_934ad9696a4d',
      })
      apiMocks.customFetch.mockImplementation(async (url: string) =>
        url.includes('/history')
          ? [{ id: 'proposal-turn', preview_text: answer.document.plain_text }]
          : [sessionSummary({ id: sessionId, title: 'Proposal preview' })]
      )
      if (source === 'resident') {
        const store = new ChatTranscriptStore()
        store.reset(sessionId)
        const snapshot = {
          ...store.getSnapshot(sessionId),
          messages: [{
            id: 1,
            role: 'strategist' as const,
            content: answer.document.plain_text,
            timestamp: '',
            ...answer,
          }],
        }
        vi.spyOn(store, 'getSnapshot').mockReturnValue(snapshot)
        chatStreamMocks.current = { store }
      }
      const onSessionSelect = vi.fn()
      render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={onSessionSelect} onNewSession={vi.fn()} />)
      const title = await screen.findByText('Proposal preview')
      fireEvent.pointerEnter(title.closest('.group') as HTMLElement)
      expect(await screen.findByText('Your changes are ready to review.')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
      expect(document.querySelector('[data-answer-proposal]')).toBeNull()
      expect(apiMocks.customFetch.mock.calls.some(([url]) => String(url).includes('/history'))).toBe(source === 'history')
      fireEvent.click(title)
      expect(onSessionSelect).toHaveBeenCalledWith(sessionId)
    }
  )

  it('shows an explicit empty text state for a reply containing only an action card', async () => {
    const answer = attributedAnswerFixture('')
    answer.document.blocks = [{ type: 'proposal_ref', block_id: 'only-card', group_id: 'old-group' }]
    apiMocks.customFetch.mockImplementation(async (url: string) => url.includes('/history')
      ? [{ id: 'only-card-answer', preview_text: answer.document.plain_text }]
      : [sessionSummary({ id: 'only-card', title: 'Card reply' })])
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const row = (await screen.findByRole('button', { name: 'Card reply' })).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(row)
    expect(await screen.findByText('No text preview available.')).toBeInTheDocument()
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument()
  })

  it('reveals a fast preview without presenting an intermediate loading message', async () => {
    let resolveHistory!: (rows: unknown[]) => void
    apiMocks.customFetch.mockImplementation((url: string) =>
      url.includes('/history')
        ? new Promise((resolve) => { resolveHistory = resolve })
        : Promise.resolve([sessionSummary({ id: 'fast-preview', title: 'Fast preview' })])
    )
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const row = (await screen.findByRole('button', { name: 'Fast preview' })).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(row)
    await waitFor(() => expect(resolveHistory).toBeDefined())
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument()
    expect(screen.getByRole('tooltip')).toBeInTheDocument()
    expect(document.querySelector('.session-preview-summary')).toBeNull()
    await act(async () => resolveHistory([{ id: 'fast-answer', preview_text: 'Ready immediately.' }]))
    expect(await screen.findByText('Ready immediately.')).toBeInTheDocument()
    expect(document.querySelector('.session-preview-summary')).toHaveTextContent('Ready immediately.')
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument()
  })

  it('omits pending preview text and renders failure and recovery on retry', async () => {
    let rejectHistory!: (error: Error) => void
    let calls = 0
    const answer = attributedAnswerFixture('Recovered history preview')
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (!url.includes('/history')) return Promise.resolve([sessionSummary({ id: 'preview-retry', title: 'Retry preview' })])
      if (++calls === 1) return new Promise((_resolve, reject) => { rejectHistory = reject })
      return Promise.resolve([{ id: 'recovered', preview_text: answer.document.plain_text }])
    })
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const row = (await screen.findByRole('button', { name: 'Retry preview' })).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(row)
    await waitFor(() => expect(rejectHistory).toBeDefined())
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument()
    expect(document.querySelector('.session-preview-summary')).toBeNull()
    await act(async () => rejectHistory(new Error('History unavailable')))
    expect(await screen.findByText('Could not load preview.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry', exact: true }))
    expect(await screen.findByText('Recovered history preview')).toBeInTheDocument()
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument()
    expect(calls).toBe(2)
  })

  it('does not fetch while rapidly crossing 50 rows; loads one settled preview and allows it to fill the cache after leave', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    let historySignal: AbortSignal | undefined
    apiMocks.customFetch.mockImplementation((url: string, _options: unknown, signal: AbortSignal) => {
      if (url.includes('/history')) {
        historySignal = signal
        return new Promise(() => {})
      }
      return Promise.resolve(Array.from({ length: 50 }, (_, index) =>
        sessionSummary({ id: `rapid-${index}`, title: `Rapid chat ${index}` })
      ))
    })
    render(<ChatSessionSidebar variant="embedded" groupMode="none" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    await screen.findByRole('button', { name: 'Rapid chat 0' })
    const rows = screen.getAllByRole('button', { name: /^Rapid chat/ }).map((button) => button.closest('.sidebar-row') as HTMLElement)
    expect(rows).toHaveLength(50)
    for (const row of rows) {
      fireEvent.pointerEnter(row, { pointerType: 'mouse' })
      act(() => vi.advanceTimersByTime(10))
      fireEvent.pointerLeave(row)
    }
    expect(apiMocks.customFetch.mock.calls.filter(([url]) => String(url).includes('/history'))).toHaveLength(0)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    const last = rows[rows.length - 1]
    fireEvent.pointerEnter(last, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    await waitFor(() => expect(historySignal).toBeDefined())
    expect(apiMocks.customFetch.mock.calls.filter(([url]) => String(url).includes('/history'))).toHaveLength(1)
    fireEvent.pointerLeave(last)
    act(() => vi.advanceTimersByTime(100))
    expect(historySignal?.aborted).toBe(false)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })

  it.each(['unloaded', 'resident'] as const)('follows 50 %s rows without remounting or fetching unsettled history', async (source) => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    if (source === 'resident') {
      const store = new ChatTranscriptStore()
      store.reset('warm-0')
      const answer = attributedAnswerFixture('Resident preview with its canonical evidence.')
      const snapshot = {
        ...store.getSnapshot('warm-0'),
        historyReady: true,
        messages: [{ id: 1, role: 'strategist' as const, content: '', timestamp: '', ...answer }],
      }
      vi.spyOn(store, 'getSnapshot').mockReturnValue(snapshot)
      chatStreamMocks.current = { store }
    }
    apiMocks.customFetch.mockImplementation((url: string) => url.includes('/history')
      ? new Promise(() => {})
      : Promise.resolve(Array.from({ length: 51 }, (_, index) =>
        sessionSummary({ id: `warm-${index}`, title: `Warm chat ${index}` }))))
    const commits = vi.fn()
    render(<Profiler id="sidebar" onRender={commits}><ChatSessionSidebar variant="embedded" groupMode="none" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} /></Profiler>)
    const first = (await screen.findByRole('button', { name: 'Warm chat 0' })).closest('.sidebar-row') as HTMLElement
    const rows = screen.getAllByRole('button', { name: /^Warm chat/ })
      .filter((button) => button.textContent !== 'Warm chat 0')
      .map((button) => button.closest('.sidebar-row') as HTMLElement)
    fireEvent.pointerEnter(first, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    expect(screen.getByRole('tooltip')).toBeInTheDocument()
    const popup = screen.getByRole('tooltip')
    const body = popup.querySelector('.codex-session-hover-body')
    commits.mockClear()
    apiMocks.customFetch.mockClear()
    fireEvent.pointerLeave(first)
    for (const row of rows) {
      fireEvent.pointerEnter(row, { pointerType: 'mouse' })
      expect(screen.getByRole('tooltip')).toBe(popup)
      expect(popup.querySelector('.codex-session-hover-body')).toBe(body)
      expect(popup).toHaveTextContent(row.textContent ?? '')
      const beforeMoves = commits.mock.calls.length
      for (let move = 0; move < 10; move++) fireEvent.pointerMove(row, { pointerType: 'mouse' })
      expect(commits.mock.calls.length).toBe(beforeMoves)
      act(() => vi.advanceTimersByTime(10))
      fireEvent.pointerLeave(row)
    }
    const measurements = {
      historyRequests: apiMocks.customFetch.mock.calls.filter(([url]) => String(url).includes('/history')).length,
      reactCommits: commits.mock.calls.length,
    }
    expect(measurements.historyRequests).toBe(0)
    const last = rows[rows.length - 1]
    fireEvent.pointerEnter(last, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    expect(apiMocks.customFetch.mock.calls.filter(([url]) => String(url).includes('/history'))).toHaveLength(source === 'resident' ? 0 : 1)
  })

  it('clears the previous answer immediately when following an uncached session', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => url.includes('/history')
      ? Promise.resolve([{ id: 'answer', preview_text: 'First session answer.' }])
      : Promise.resolve([
        sessionSummary({ id: 'first', title: 'First chat' }),
        sessionSummary({ id: 'second', title: 'Second chat' }),
      ]))
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const first = (await screen.findByRole('button', { name: 'First chat' })).closest('.sidebar-row') as HTMLElement
    const second = screen.getByRole('button', { name: 'Second chat' }).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(first)
    await screen.findByText('First session answer.')
    const popup = screen.getByRole('tooltip')
    apiMocks.customFetch.mockClear()
    fireEvent.pointerLeave(first)
    fireEvent.pointerEnter(second)
    expect(screen.getByRole('tooltip')).toBe(popup)
    expect(popup).toHaveTextContent('Second chat')
    expect(popup).not.toHaveTextContent('First session answer.')
    expect(apiMocks.customFetch).not.toHaveBeenCalled()
    fireEvent.pointerLeave(second)
  })

  it('owns one hover surface across row switches, pointer handoff, and Escape', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    apiMocks.customFetch.mockImplementation(async (url: string) => url.includes('/history') ? [] : [
      sessionSummary({ id: 'first', title: 'First chat' }),
      sessionSummary({ id: 'second', title: 'Second chat' }),
    ])
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const first = (await screen.findByRole('button', { name: 'First chat' })).closest('.sidebar-row') as HTMLElement
    const second = screen.getByRole('button', { name: 'Second chat' }).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(first, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    const popup = screen.getByRole('tooltip')
    const body = popup.querySelector('.codex-session-hover-body')
    expect(popup).toHaveClass('codex-session-hover')
    expect(popup).not.toHaveClass('border', 'animate-in', 'zoom-in-95')
    expect(first.querySelector('button[title]')).toBeNull()
    fireEvent.pointerLeave(first)
    fireEvent.pointerEnter(popup)
    act(() => vi.advanceTimersByTime(150))
    expect(screen.getAllByRole('tooltip')).toHaveLength(1)
    fireEvent.pointerLeave(popup)
    fireEvent.pointerEnter(second, { pointerType: 'mouse' })
    expect(screen.getByRole('tooltip')).toBe(popup)
    act(() => vi.advanceTimersByTime(200))
    expect(screen.getByRole('tooltip')).toBe(popup)
    expect(popup.querySelector('.codex-session-hover-body')).toBe(body)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Second chat')
    fireEvent.keyDown(second, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    act(() => vi.advanceTimersByTime(500))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })

  it('ignores touch hover and cancels a delayed preview on context menu', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    apiMocks.customFetch.mockImplementation(async (url: string) => url.includes('/history') ? [] : [sessionSummary({ id: 'touch', title: 'Touch chat' })])
    render(<ChatSessionSidebar variant="embedded" currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />)
    const row = (await screen.findByRole('button', { name: 'Touch chat' })).closest('.sidebar-row') as HTMLElement
    fireEvent.pointerEnter(row, { pointerType: 'touch' })
    act(() => vi.advanceTimersByTime(200))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    fireEvent.pointerEnter(row, { pointerType: 'mouse' })
    fireEvent.contextMenu(row, { clientX: 48, clientY: 72 })
    act(() => vi.advanceTimersByTime(500))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(screen.getByRole('menu')).toBeInTheDocument()
  })

  it('delays the first preview but follows subsequent rows immediately', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
    })
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'hover-first', title: 'First hover target' }),
      sessionSummary({ id: 'hover-second', title: 'Second hover target' }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const firstRow = (await screen.findByText('First hover target')).closest('.group')
    const secondRow = screen.getByText('Second hover target').closest('.group')
    expect(firstRow).not.toBeNull()
    expect(secondRow).not.toBeNull()

    fireEvent.pointerEnter(firstRow as HTMLElement)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

    act(() => vi.advanceTimersByTime(199))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1))
    expect(within(screen.getByRole('tooltip')).getByText('First hover target')).toBeInTheDocument()

    fireEvent.pointerLeave(firstRow as HTMLElement)
    fireEvent.pointerEnter(secondRow as HTMLElement)
    const popup = screen.getByRole('tooltip')
    expect(popup).toHaveTextContent('Second hover target')
    act(() => vi.advanceTimersByTime(199))
    expect(screen.getByRole('tooltip')).toBe(popup)
    expect(popup).toHaveTextContent('Second hover target')
    act(() => vi.advanceTimersByTime(1))
    expect(within(screen.getByRole('tooltip')).getByText('Second hover target')).toBeInTheDocument()
  })

  it('uses the Electron native session menu when the desktop bridge is available', async () => {
    let resolveMenu!: (action: 'rename') => void
    const showSessionContextMenu = vi.fn(
      () =>
        new Promise<'rename'>((resolve) => {
          resolveMenu = resolve
        })
    )
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: { showSessionContextMenu },
    })
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({ id: 'native-context-session', title: 'Native planning' }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    const title = await screen.findByText('Native planning')
    fireEvent.contextMenu(title)

    expect(showSessionContextMenu).toHaveBeenCalledWith({ canModify: true, isPinned: false })
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Pin session' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive session' })).not.toBeInTheDocument()

    await act(async () => resolveMenu('rename'))

    const input = await screen.findByRole('textbox', { name: 'Session name' })
    expect(input).toHaveValue('Native planning')
    expect(input).toHaveFocus()
  })

  it('pins a chat from the Electron native session menu', async () => {
    let resolveMenu!: (action: 'pin') => void
    const showSessionContextMenu = vi.fn(
      () =>
        new Promise<'pin'>((resolve) => {
          resolveMenu = resolve
        })
    )
    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: { showSessionContextMenu },
    })
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        return Promise.resolve([
          sessionSummary({ id: 'native-pin-session', title: 'Pin this plan' }),
        ])
      }
      return Promise.resolve({
        session_id: 'native-pin-session',
        is_pinned: true,
        is_archived: false,
        archived_at: null,
      })
    })

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
      />
    )

    fireEvent.contextMenu(await screen.findByText('Pin this plan'))
    await act(async () => resolveMenu('pin'))

    await waitFor(() => {
      expect(apiMocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/native-pin-session/organization',
        {
          method: 'PUT',
          body: { is_pinned: true },
        }
      )
    })
    expect(screen.getByText('Pinned')).toBeInTheDocument()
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
      apiMocks.customFetch.mock.calls.some(([url]) => String(url).includes('/history?preview=true'))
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

  it('ignores an older session-list response that resolves after a newer refresh', async () => {
    let resolveFirst!: (sessions: SessionSummary[]) => void
    let resolveSecond!: (sessions: SessionSummary[]) => void
    let requestCount = 0
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url !== '/agents/sessions?limit=2000') return Promise.resolve([])
      requestCount += 1
      return new Promise<SessionSummary[]>((resolve) => {
        if (requestCount === 1) resolveFirst = resolve
        else resolveSecond = resolve
      })
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )
    await waitFor(() => expect(requestCount).toBe(1))

    invalidateChatSessionList()
    await waitFor(() => expect(requestCount).toBe(2))

    await act(async () => {
      resolveSecond([sessionSummary({ id: 'new-session', title: 'Newest state' })])
    })
    expect(await screen.findByText('Newest state')).toBeInTheDocument()

    await act(async () => {
      resolveFirst([sessionSummary({ id: 'old-session', title: 'Stale state' })])
    })

    expect(screen.getByText('Newest state')).toBeInTheDocument()
    expect(screen.queryByText('Stale state')).not.toBeInTheDocument()
  })

  it('does not restore an archived session from a list request that was already in flight', async () => {
    let resolveStaleList!: (sessions: SessionSummary[]) => void
    let listRequestCount = 0
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions?limit=2000') {
        listRequestCount += 1
        if (listRequestCount === 1) {
          return Promise.resolve([
            sessionSummary({ id: 'archive-race-session', title: 'Archive race' }),
          ])
        }
        return new Promise<SessionSummary[]>((resolve) => {
          resolveStaleList = resolve
        })
      }
      if (url === '/agents/sessions/archive-race-session/organization') {
        return Promise.resolve({
          session_id: 'archive-race-session',
          is_pinned: false,
          is_archived: true,
          archived_at: '2026-07-14T02:00:00Z',
        })
      }
      return Promise.resolve([])
    })

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )
    const title = await screen.findByText('Archive race')

    invalidateChatSessionList()
    await waitFor(() => expect(listRequestCount).toBe(2))

    fireEvent.contextMenu(title, { clientX: 48, clientY: 72 })
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Archive' }))
    await waitFor(() => expect(screen.queryByText('Archive race')).not.toBeInTheDocument())

    await act(async () => {
      resolveStaleList([sessionSummary({ id: 'archive-race-session', title: 'Archive race' })])
    })

    expect(screen.queryByText('Archive race')).not.toBeInTheDocument()
  })

  it('shows approval status only for sessions with live pending approval', async () => {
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
    expect(screen.getAllByRole('status', { name: 'Needs approval' })).toHaveLength(1)
  })

  it('renders session summaries from the sessions endpoint without title lookup', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
    })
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
          sessionSummary({
            id: 'goal-funds-session',
            title: 'Goal contribution',
            proposalKinds: ['goal_funds'],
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

    expect(screen.getByText('Goal contribution')).toBeInTheDocument()
    expect(screen.queryByText('Lunch log')).not.toBeInTheDocument()
    expect(CHAT_SESSION_TAG_FILTERS.some((option) => option.value === 'savings')).toBe(false)
  })

  it('filters sessions by the Automation tag', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-session',
        title: 'Scheduled brief',
        automationId: 'automation-1',
        automationName: 'Morning brief',
      }),
      sessionSummary({ id: 'regular-session', title: 'General question' }),
    ])

    render(
      <ChatSessionSidebar
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        tagFilter="automation"
      />
    )

    await waitFor(() => expect(screen.getByText('Scheduled brief')).toBeInTheDocument())
    expect(screen.queryByText('General question')).not.toBeInTheDocument()
  })

  it('groups sessions by proposal tag and keeps untagged sessions visible', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'transaction-session',
        title: 'Lunch log',
        proposalKinds: ['transaction_batch', 'budget_plan'],
      }),
      sessionSummary({
        id: 'goal-session',
        title: 'Goal setup',
        proposalKinds: ['goal'],
      }),
      sessionSummary({
        id: 'goal-funds-session',
        title: 'Goal release',
        proposalKinds: ['goal_funds'],
      }),
      sessionSummary({
        id: 'automation-session',
        title: 'Scheduled brief',
        automationId: 'automation-1',
        automationName: 'Morning brief',
      }),
      sessionSummary({ id: 'untagged-session', title: 'General question' }),
    ])

    render(
      <ChatSessionSidebar
        variant="embedded"
        currentSessionId=""
        onSessionSelect={vi.fn()}
        onNewSession={vi.fn()}
        groupMode="tag"
      />
    )

    await waitFor(() => expect(screen.getAllByText('Lunch log')).toHaveLength(2))
    expect(screen.getByText('Transaction')).toBeInTheDocument()
    expect(screen.getByText('Budget')).toBeInTheDocument()
    expect(screen.getByText('Goal')).toBeInTheDocument()
    expect(screen.getByText('Goal release')).toBeInTheDocument()
    expect(screen.getByText('Automation')).toBeInTheDocument()
    expect(screen.getByText('Scheduled brief')).toBeInTheDocument()
    expect(screen.getByText('Untagged')).toBeInTheDocument()
    expect(screen.queryByText('Today')).not.toBeInTheDocument()

    const goalGroup = screen.getByRole('button', { name: 'Collapse Goal group' })
    expect(goalGroup).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(goalGroup)
    expect(screen.queryByRole('button', { name: 'Goal setup' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Goal release' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Goal setup')).not.toBeInTheDocument())
    const collapsedGoalGroup = screen.getByRole('button', { name: 'Expand Goal group' })
    expect(collapsedGoalGroup).toHaveAttribute('aria-expanded', 'false')
  })

  it('links live Automation sources and labels deleted definitions', async () => {
    const onAutomationSelect = vi.fn()
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-chat',
        title: 'Morning brief',
        automationId: 'automation-1',
        automationName: 'Morning brief',
      }),
      sessionSummary({
        id: 'deleted-automation-chat',
        title: 'Archived brief',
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

  it('renders the session title returned by the API without parsing Automation suffixes', async () => {
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'manually-renamed-automation-chat',
        title: 'Dream profile consolidation · Personal',
        source: 'manual',
        automationId: 'automation-1',
        automationName: 'Dream profile consolidation',
      }),
    ])

    render(
      <ChatSessionSidebar currentSessionId="" onSessionSelect={vi.fn()} onNewSession={vi.fn()} />
    )

    expect(await screen.findByText('Dream profile consolidation · Personal')).toBeInTheDocument()
  })

  it('shows Automation source and chat tags when an embedded session is hovered', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
    })
    apiMocks.customFetch.mockResolvedValue([
      sessionSummary({
        id: 'automation-chat',
        title: 'Weekly close',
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

    const title = await screen.findByText('Weekly close')
    expect(
      screen.queryByText('Weekly bookkeeping · 2026-06-06 12:00 HKT · Attempt 1')
    ).not.toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Automation session' })).toBeInTheDocument()
    const row = title.closest('.group')
    expect(row).not.toBeNull()

    fireEvent.pointerEnter(row as HTMLElement)

    const tooltip = await screen.findByRole('tooltip')
    expect(within(tooltip).getAllByText('Weekly close')).not.toHaveLength(0)
    expect(within(tooltip).getByText('Transaction')).toBeInTheDocument()
    expect(within(tooltip).getByText('Budget')).toBeInTheDocument()

    const scrollContainer = row?.closest('.overflow-y-auto')
    expect(scrollContainer).not.toBeNull()
    fireEvent.scroll(scrollContainer as HTMLElement)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

    fireEvent.pointerEnter(row as HTMLElement)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

    act(() => vi.advanceTimersByTime(120))
    fireEvent.pointerMove(row as HTMLElement)
    expect(await screen.findByRole('tooltip')).toBeInTheDocument()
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
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
    })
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

    expect(screen.getByText('No chats match these filters')).toBeInTheDocument()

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
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'],
      shouldAdvanceTime: true,
    })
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
