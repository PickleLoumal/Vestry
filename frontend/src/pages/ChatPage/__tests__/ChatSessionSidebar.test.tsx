import { toastIcons } from '@/components/ui/toast-icons'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

describe('ChatSessionSidebar', () => {
  beforeEach(() => {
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
    vi.useRealTimers()
    vi.restoreAllMocks()
    Reflect.deleteProperty(window, 'vestryDesktop')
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
          {options.cancel}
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
        expect(toastMocks.success).not.toHaveBeenCalledWith('Chat restored', { icon: toastIcons.restore })
      } else {
        expect(await screen.findByText('Undo this archive')).toBeInTheDocument()
        expect(screen.getByText('Pinned')).toBeInTheDocument()
        expect(toastMocks.success).toHaveBeenCalledWith('Chat restored', { icon: toastIcons.restore })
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

  it('lets long titles scroll on pointer hover and retains their keyboard preview', async () => {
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
    act(() => vi.advanceTimersByTime(500))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    act(() => {
      button.focus()
      vi.advanceTimersByTime(450)
    })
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

  it('delays the first session preview and switches an engaged preview immediately', async () => {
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

    act(() => vi.advanceTimersByTime(449))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1))
    expect(within(screen.getByRole('tooltip')).getByText('First hover target')).toBeInTheDocument()

    fireEvent.pointerLeave(firstRow as HTMLElement)
    fireEvent.pointerEnter(secondRow as HTMLElement)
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
    expect(screen.getByText('Newest state')).toBeInTheDocument()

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
