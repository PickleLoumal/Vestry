/**
 * ChatPage integration (VES-168 event-sourcing rewrite).
 *
 * The page is now a pure subscriber to the resident transcript store fed by the
 * chat WebSocket. These tests render the page inside a real
 * {@link ChatStreamProvider} with a faked {@link ChatWsClient}, drive runtime
 * events through the store, and assert the rendered transcript.
 *
 * Behaviours that were asserted in the SSE era and are now intentionally gone:
 *   - abort the previous stream on a new request (server serializes turns)
 *   - abort the active run on session switch (b-no-session-switch-interrupt)
 *   - abort the active run on unmount (F2 — the actor owns the run)
 * The "no interrupt on session switch" guarantee is asserted positively below.
 */

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

interface ChatSessionApi {
  onSessionSelect: (sessionId: string) => void
  onNewSession: () => void
}

// The session sidebar lives in AppLayout, not ChatPage; the page exposes its
// session controls through `setChatSessionApi` on the outlet context. Capture
// that registration so tests can drive session switches directly.
const routerMocks = vi.hoisted(() => ({
  chatSessionApi: { current: null as ChatSessionApi | null },
}))

vi.mock('react-router-dom', () => ({
  useLocation: () => ({ pathname: '/chat', search: '' }),
  useNavigate: () => vi.fn(),
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: (api: ChatSessionApi | null) => {
      routerMocks.chatSessionApi.current = api
    },
  }),
}))

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ApiError: class ApiError extends Error {
    status: number
    body: unknown
    constructor(status: number, body: unknown) {
      super('api-error')
      this.status = status
      this.body = body
    }
  },
}))

vi.mock('@/shared/api/fetcher', () => ({
  customFetch: apiMocks.customFetch,
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ reportingCurrency: 'HKD' }),
}))

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null
    handlers: Record<string, (...args: unknown[]) => void> = {}
    constructor() {
      FakeChatWsClient.latest = this
    }
    setHandlers(handlers: Record<string, (...args: unknown[]) => void>) {
      this.handlers = handlers
    }
    connect = vi.fn(async () => {})
    close = vi.fn()
    send = vi.fn()
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    emitEnvelope(envelope: RuntimeEnvelope) {
      this.handlers.onEnvelope?.(envelope)
    }
    replayComplete(seq = 0, source: 'events' | 'legacy' = 'events') {
      this.handlers.onReplayComplete?.(seq, source)
    }
  }
  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsClient: wsMocks.FakeChatWsClient,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      authenticated: true,
      id: 'user-1',
      username: 'jiajun',
      displayName: 'Alex Chen',
      avatarUrl: null,
      isAdmin: false,
      expiresInSeconds: 3600,
    },
  }),
}))

vi.mock('../ChatInput', () => ({
  ChatInput: ({
    input,
    setInput,
    handleSend,
    isProcessing,
    onAddFiles,
  }: {
    input: string
    setInput: (value: string) => void
    handleSend: () => void
    isProcessing: boolean
    onAddFiles?: (files: FileList) => void
  }) => (
    <div>
      <input
        aria-label="chat-input"
        value={input}
        onChange={(event) => setInput((event.target as HTMLInputElement).value)}
      />
      <button type="button" aria-label="send" onClick={handleSend}>
        send
      </button>
      <span data-testid="processing-state">{String(isProcessing)}</span>
      <input
        type="file"
        aria-label="mock-csv-file"
        onChange={(event) => {
          if (event.target.files) onAddFiles?.(event.target.files)
        }}
      />
    </div>
  ),
}))

vi.mock('../TranscriptRow', () => ({
  TranscriptRow: ({ msg }: { msg: { id: number; content: string } }) => (
    <div data-testid={`message-${msg.id}`}>{msg.content}</div>
  ),
}))

vi.mock('../ThinkingBlock', async () => {
  const actual = await vi.importActual<typeof import('../ThinkingBlock')>('../ThinkingBlock')
  return {
    ...actual,
    ThinkingBlock: ({
      steps = [],
      runTimeline = [],
      renderRunItem,
      isComplete,
    }: {
      steps?: unknown[]
      runTimeline?: Array<{
        kind: string
        callId?: string
        itemId?: string
        groupId?: string
        text?: string
      }>
      renderRunItem?: (item: never) => ReactNode
      isComplete: boolean
    }) => (
      <div data-testid="thinking-block">
        {steps.length + runTimeline.length}:{String(isComplete)}
        {runTimeline.map((item, index) => (
          <div
            key={item.callId ?? item.itemId ?? item.groupId ?? `${item.kind}-${index}`}
            data-run-timeline-item={item.kind}
          >
            {item.kind === 'commentary' ? item.text : renderRunItem?.(item as never)}
          </div>
        ))}
      </div>
    ),
  }
})

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => <div data-testid="gradual-blur" />,
}))

vi.mock('@/components/widgets', () => ({
  AttributedAnswerRenderer: ({
    answer,
  }: {
    answer: { document: { plain_text: string }; attribution: { graph_id: string } }
  }) => (
    <div data-testid="attributed-answer-renderer" data-graph-id={answer.attribution.graph_id}>
      {answer.document.plain_text}
    </div>
  ),
  FormulaAccordion: ({ formulas }: { formulas: Record<string, string> }) => (
    <div data-testid="formula-accordion">{Object.keys(formulas).join(',')}</div>
  ),
}))

vi.mock('framer-motion', () => {
  const motion = new Proxy(
    {},
    {
      get:
        () =>
        ({ children, ...props }: { children?: ReactNode }) => <div {...props}>{children}</div>,
    }
  )
  return {
    motion,
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
    LayoutGroup: ({ children }: { children?: ReactNode }) => <>{children}</>,
    useReducedMotion: () => true,
  }
})

import { ChatStreamProvider, useChatStream } from '@/components/chat/ChatStreamProvider'
import ChatPage from '../ChatPage'
import { chatPageActions } from '../chatPageReducer'
import type { ChatTranscriptStore } from '../chatTranscriptStore'

let storage: Record<string, string> = {}
let queryClient: QueryClient
let seq = 0
let transcriptStore: ChatTranscriptStore | null = null

const StoreProbe = () => {
  transcriptStore = useChatStream().store
  return null
}

const env = (event: RuntimeStreamEvent): RuntimeEnvelope => ({ globalSeq: ++seq, event })
const client = () => wsMocks.FakeChatWsClient.latest
const sentOps = () => client()?.send.mock.calls.map((c) => c[0]) ?? []
const opNames = () => sentOps().map((op) => (op as { op?: string }).op)
const selectSession = (id: string) => {
  act(() => {
    routerMocks.chatSessionApi.current?.onSessionSelect(id)
  })
}

const runStarted = (runId: string, input: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_started", "run_id": "${runId}", "sequence": 0,
    "input": "${input}", "thread_id": "s", "metadata": {}
  }`)

const runCompleted = (runId: string, text: string): RuntimeStreamEvent => {
  const answer = attributedAnswerFixture(text, { runId, sessionId: 's' })
  return {
    event: 'run_completed',
    run_id: runId,
    sequence: 3,
    node: null,
    output: {
      document: answer.document,
      attribution: answer.attribution,
      artifacts: [],
      usage: null,
      duration_ms: 1200,
      provider_model: null,
    },
  }
}

const runFailed = (runId: string, message: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_failed", "run_id": "${runId}", "sequence": 3,
    "error": { "code": "provider_error", "message": "${message}", "retryable": true }
  }`)

const askUserQuestion = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_permission_request", "run_id": "${runId}", "sequence": 2,
    "call_id": "call-question-1", "tool_name": "ask_user_question",
    "display": {
      "schema_version": 2, "user_facing_name": "Clarification", "group": "chat",
      "collapse_kind": "default", "result_kind": "approval",
      "transparent_wrapper": false, "render_grouped": false, "hidden": false,
      "state": "pending", "capability_kind": "action", "interaction_kind": "question",
      "activity_surface": "work", "result_surface": "interaction"
    },
    "arguments": {
      "request_id": "request-account-1",
      "questions": [{
        "question_id": "question-account",
        "question": "How should I classify this account?", "header": "Account type",
        "multiSelect": false,
        "options": [
          { "label": "Checking", "description": "Daily spending" },
          { "label": "Savings", "description": "Cash reserve" }
        ]
      }]
    },
    "reason": "More context is needed.", "matched_rule": "ask-user"
  }`)

const askUserQuestionResolved = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_permission_resolved", "run_id": "${runId}", "sequence": 3,
    "call_id": "call-question-1", "tool_name": "ask_user_question",
    "display": {
      "schema_version": 2, "user_facing_name": "Clarification", "group": "chat",
      "collapse_kind": "default", "result_kind": "approval",
      "transparent_wrapper": false, "render_grouped": false, "hidden": false,
      "state": "allow", "capability_kind": "action", "interaction_kind": "question",
      "activity_surface": "work", "result_surface": "interaction"
    },
    "decision": "allow", "reason": "User answered.", "matched_rule": "user-decision"
  }`)

const askUserQuestionResult = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_result", "run_id": "${runId}", "sequence": 4,
    "call_id": "call-question-1", "tool_name": "ask_user_question",
    "display": {
      "schema_version": 2, "user_facing_name": "Clarification", "group": "chat",
      "collapse_kind": "default", "result_kind": "approval",
      "transparent_wrapper": false, "render_grouped": false, "hidden": false,
      "state": "success", "capability_kind": "action", "interaction_kind": "question",
      "activity_surface": "work", "result_surface": "interaction"
    },
    "status": "success", "summary": "Captured answer.",
    "output": { "answers_by_id": { "question-account": "Checking" } },
    "artifacts": [], "duration_ms": 5
  }`)

const onboardingDraftUpdated = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_result", "run_id": "${runId}", "sequence": 2,
    "call_id": "call-draft-1", "tool_name": "onboarding_profile_goals_draft_update",
    "status": "success", "summary": "Updated onboarding draft.",
    "output": {"profile_focus": "style"}, "artifacts": []
  }`)

const renderChatPage = (props: React.ComponentProps<typeof ChatPage> = {}) =>
  render(
    <QueryClientProvider client={queryClient}>
      <ChatStreamProvider>
        <StoreProbe />
        <ChatPage {...props} />
      </ChatStreamProvider>
    </QueryClientProvider>
  )

const sendMessage = (message: string) => {
  fireEvent.change(screen.getByLabelText('chat-input'), { target: { value: message } })
  fireEvent.click(screen.getByRole('button', { name: 'send' }))
}

describe('ChatPage (event-sourced)', () => {
  beforeEach(() => {
    storage = {}
    seq = 0
    wsMocks.FakeChatWsClient.latest = null
    transcriptStore = null
    routerMocks.chatSessionApi.current = null
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => (key in storage ? storage[key] : null),
      setItem: (key: string, value: string) => {
        storage[key] = value
      },
      removeItem: (key: string) => {
        delete storage[key]
      },
      clear: () => {
        storage = {}
      },
      key: () => null,
      get length() {
        return Object.keys(storage).length
      },
    } as Storage)
    vi.spyOn(console, 'error').mockImplementation(() => {})
    apiMocks.customFetch.mockReset()
    apiMocks.customFetch.mockResolvedValue([])
  })

  it('uploads a CSV from the chat composer and shows its conversational status card', async () => {
    apiMocks.customFetch.mockImplementation((url: string, options?: { method?: string }) => {
      if (url === '/imports/csv' && options?.method === 'POST') {
        return Promise.resolve({
          id: 'import-chat-1',
          filename: 'statement.csv',
          status: 'queued',
          version: 1,
          counts: {
            total: 0,
            importable: 0,
            included: 0,
            excluded: 0,
            duplicates: 0,
            exceptions: 0,
          },
          progress: { stage: 'upload', completed: 0, total: 1, percent: 0 },
          created_at: '2026-07-11T00:00:00Z',
          updated_at: '2026-07-11T00:00:00Z',
        })
      }
      return Promise.resolve([])
    })
    renderChatPage()
    const file = new File(['Date,Amount\n2026-07-01,-42'], 'statement.csv', {
      type: 'text/csv',
    })

    fireEvent.change(screen.getByLabelText('mock-csv-file'), {
      target: { files: [file] },
    })

    expect(await screen.findByRole('heading', { name: 'statement.csv' })).toBeInTheDocument()
    expect(screen.getAllByText('Queued for analysis').length).toBeGreaterThan(0)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('renders an actionable empty-state prompt', () => {
    renderChatPage()
    expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument()
  })

  it('binds a guided chat to its server-owned session', async () => {
    renderChatPage({ mode: 'onboarding', fixedSessionId: 'onboarding-session-1' })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('onboarding-session-1', 0)
    })
    expect(screen.getByTestId('chat-page-surface')).toHaveClass('bg-transparent')
    expect(screen.getByTestId('chat-main-surface')).toHaveClass('bg-transparent')
    expect(screen.queryByTestId('chat-composer-background')).not.toBeInTheDocument()
  })

  it('groups each user message more closely with its strategist answer', async () => {
    const sessionId = 'message-spacing-session'
    const { container } = renderChatPage({ fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))

    act(() => {
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          { id: 1, role: 'user', content: 'First question', timestamp: '10:00:00' },
          {
            id: 2,
            role: 'strategist',
            content: 'First answer',
            timestamp: '10:00:01',
            sseComplete: true,
          },
          { id: 3, role: 'user', content: 'Second question', timestamp: '10:01:00' },
        ])
      )
    })

    const answer = container.querySelector('[data-chat-message-role="strategist"]')
    const nextQuestion = container.querySelectorAll('[data-chat-message-role="user"]')[1]
    expect(answer).toHaveClass('mt-8', 'md:mt-10')
    expect(nextQuestion).toHaveClass('mt-16', 'md:mt-24')
  })

  it('hides strategist logos from real onboarding messages', async () => {
    const sessionId = 'onboarding-session-1'
    const answer = attributedAnswerFixture('Let’s continue your profile.', {
      runId: 'run-onboarding',
      sessionId,
    })
    renderChatPage({ mode: 'onboarding', fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))

    act(() => {
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          {
            id: 1,
            role: 'strategist',
            content: 'Let’s continue your profile.',
            timestamp: '10:00:00',
            isLoading: false,
            sseComplete: true,
            document: answer.document,
            attribution: answer.attribution,
          },
        ])
      )
    })

    expect(await screen.findByText('Let’s continue your profile.')).toBeInTheDocument()
    expect(screen.queryByTestId('strategist-row-logo')).not.toBeInTheDocument()
  })

  it('renders the onboarding guide without strategist logo or thinking chrome', async () => {
    renderChatPage({
      mode: 'onboarding',
      fixedSessionId: 'onboarding-session-1',
      onboardingIntro: 'Hello, I am Vestry, your personal financial advisor.',
    })

    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    act(() => {
      client()?.replayComplete()
    })

    const intro = await screen.findByTestId('onboarding-intro')
    expect(intro).toHaveTextContent('Hello, I am Vestry, your personal financial advisor.')
    expect(screen.queryByTestId('strategist-row-logo')).not.toBeInTheDocument()
    expect(screen.queryByTestId('thinking-block')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copy response' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More options' })).toBeInTheDocument()
    expect(sentOps()).not.toContainEqual(expect.objectContaining({ op: 'user_turn' }))
  })

  it('keeps guided onboarding on the answer transcript without evidence tabs', async () => {
    renderChatPage({ mode: 'onboarding', fixedSessionId: 'onboarding-session-1' })
    sendMessage('I want a concise plan')

    await waitFor(() => {
      expect(screen.getAllByText('I want a concise plan').length).toBeGreaterThan(0)
    })
    expect(screen.queryByRole('navigation', { name: 'Transcript view' })).not.toBeInTheDocument()
  })

  it('uses the top-right view menu instead of transcript tabs in an active chat', async () => {
    renderChatPage()
    sendMessage('Show supporting evidence')

    await waitFor(() => {
      expect(screen.getAllByText('Show supporting evidence').length).toBeGreaterThan(0)
    })
    expect(screen.getByRole('button', { name: 'Chat view menu' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Transcript view' })).not.toBeInTheDocument()
  })

  it('notifies a guided flow when an assistant turn settles', async () => {
    const onSessionSettled = vi.fn()
    renderChatPage({
      mode: 'onboarding',
      fixedSessionId: 'onboarding-session-1',
      onSessionSettled,
    })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    act(() => {
      client()?.replayComplete()
    })
    sendMessage('Add my savings account')
    await waitFor(() => expect(screen.getByTestId('processing-state')).toHaveTextContent('true'))

    act(() => {
      client()?.emitEnvelope(env(runStarted('run_draft', 'Add my savings account')))
    })
    await waitFor(() => expect(screen.getByTestId('processing-state')).toHaveTextContent('true'))
    act(() => {
      client()?.emitEnvelope(env(runCompleted('run_draft', 'I added it to your draft.')))
    })

    await waitFor(() => expect(screen.getByTestId('processing-state')).toHaveTextContent('false'))
    await waitFor(() => expect(onSessionSettled).toHaveBeenCalledTimes(1))
  })

  it('notifies onboarding as soon as the draft tool result arrives', async () => {
    const onOnboardingDraftUpdated = vi.fn()
    renderChatPage({
      mode: 'onboarding',
      fixedSessionId: 'onboarding-session-1',
      onOnboardingDraftUpdated,
    })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    act(() => {
      client()?.replayComplete()
    })
    sendMessage('Call me Jacky')
    act(() => {
      client()?.emitEnvelope(env(runStarted('run_profile', 'Call me Jacky')))
      client()?.emitEnvelope(env(onboardingDraftUpdated('run_profile')))
    })

    await waitFor(() => expect(onOnboardingDraftUpdated).toHaveBeenCalledTimes(1))
    expect(screen.getByTestId('processing-state')).toHaveTextContent('true')

    act(() => {
      client()?.emitEnvelope(env(runCompleted('run_profile', 'Nice to meet you, Jacky.')))
    })
    await waitFor(() => expect(screen.getByTestId('processing-state')).toHaveTextContent('false'))
  })

  it('reports processing and pending-question states to a guided parent flow', async () => {
    const onInteractionStateChange = vi.fn()
    renderChatPage({
      mode: 'onboarding',
      fixedSessionId: 'onboarding-session-1',
      onInteractionStateChange,
    })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    expect(onInteractionStateChange).not.toHaveBeenCalled()
    act(() => {
      client()?.replayComplete()
    })
    await waitFor(() =>
      expect(onInteractionStateChange).toHaveBeenCalledWith({
        isProcessing: false,
        hasPendingQuestion: false,
      })
    )

    sendMessage('Add my current account')
    await waitFor(() =>
      expect(onInteractionStateChange).toHaveBeenCalledWith({
        isProcessing: true,
        hasPendingQuestion: false,
      })
    )
    act(() => {
      client()?.emitEnvelope(env(runStarted('run_question', 'Add my current account')))
      client()?.emitEnvelope(env(askUserQuestion('run_question')))
    })

    await waitFor(() =>
      expect(onInteractionStateChange).toHaveBeenCalledWith({
        isProcessing: true,
        hasPendingQuestion: true,
      })
    )
  })

  it('docks a live pending question above the composer while keeping only a compact timeline event', async () => {
    const { container } = renderChatPage()
    sendMessage('Add my current account')

    act(() => {
      client()?.emitEnvelope(env(runStarted('run_question_inline', 'Add my current account')))
      client()?.emitEnvelope(env(askUserQuestion('run_question_inline')))
    })

    await waitFor(() => {
      expect(screen.getByTestId('pending-question-dock')).toHaveTextContent(
        'How should I classify this account?'
      )
    })
    const timelineItem = container.querySelector('[data-run-timeline-item="ask_question"]')
    expect(timelineItem).toHaveTextContent('Asking 1 question')
    expect(timelineItem).not.toHaveTextContent('How should I classify this account?')
    const dock = screen.getByTestId('pending-question-dock')
    expect(dock).toHaveClass('mx-auto', 'max-w-[700px]')
    const composerInput = screen.getByLabelText('chat-input')
    expect(
      Boolean(dock.compareDocumentPosition(composerInput) & Node.DOCUMENT_POSITION_FOLLOWING)
    ).toBe(true)
    expect(dock.nextElementSibling).toContainElement(composerInput)
    expect(screen.getAllByText('How should I classify this account?')).toHaveLength(1)

    fireEvent.click(screen.getByText('Checking'))
    fireEvent.click(screen.getByRole('button', { name: /Continue/ }))

    await waitFor(() =>
      expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    )
    expect(sentOps()).toContainEqual({
      op: 'tool_permission',
      call_id: 'call-question-1',
      approved: true,
      answers: { 'question-account': 'Checking' },
    })
    expect(
      sentOps().find(
        (op) =>
          (op as { op?: string; call_id?: string }).op === 'tool_permission' &&
          (op as { call_id?: string }).call_id === 'call-question-1'
      )
    ).not.toHaveProperty('request_id')
    expect(container.querySelectorAll('[data-run-timeline-item="ask_question"]')).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: /Asked 1 question/ })).toHaveLength(1)
  })

  it('docks a pending tool permission above the composer instead of inside the work timeline', async () => {
    const sessionId = 'docked-tool-permission'
    const { container } = renderChatPage({ fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))
    const permission = {
      callId: 'call-delete-transaction',
      toolName: 'dream_profile_commit',
      decision: 'ask' as const,
      status: 'pending' as const,
      reason: 'This tool can modify state and requires approval before execution.',
      matchedRule: 'mutating-tool',
      arguments: {
        base_revision_id: 'revision-1',
        evidence_refs: ['financial_position.savings_rate_percent'],
        operations: [{ op: 'replace', path: '/financial_position' }],
        snapshot_id: 'snapshot-1',
      },
    }

    act(() => {
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          {
            id: 1,
            role: 'strategist',
            content: '',
            timestamp: '10:00:00',
            isLoading: true,
            sseComplete: false,
            toolPermissions: [permission],
            runTimeline: [
              {
                kind: 'permission',
                callId: permission.callId,
                permission,
              },
            ],
          },
        ])
      )
    })

    const dock = await screen.findByTestId('pending-tool-permission-dock')
    expect(dock).toHaveTextContent('Vestry Agent would like to update your personal profile.')
    expect(dock).not.toHaveTextContent('Base Revision Id')
    expect(dock).not.toHaveTextContent('Policy match')
    expect(dock).toHaveClass('mx-auto', 'max-w-[700px]')
    expect(dock.parentElement).toHaveClass('absolute', 'bottom-full')
    const composerInput = screen.getByLabelText('chat-input')
    expect(
      Boolean(dock.compareDocumentPosition(composerInput) & Node.DOCUMENT_POSITION_FOLLOWING)
    ).toBe(true)
    expect(dock.parentElement?.nextElementSibling).toContainElement(composerInput)
    expect(container.querySelector('[data-run-timeline-item="permission"]')).toHaveTextContent(
      'Waiting for authorization'
    )
    expect(
      screen.getAllByText('Vestry Agent would like to update your personal profile.')
    ).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))

    await waitFor(() =>
      expect(screen.queryByTestId('pending-tool-permission-dock')).not.toBeInTheDocument()
    )
    expect(await screen.findByText('Authorized')).toBeInTheDocument()
    expect(sentOps()).toContainEqual({
      op: 'tool_permission',
      call_id: permission.callId,
      approved: true,
    })
  })

  it('docks a timeline-only pending question before its tool-permission effect arrives', async () => {
    const sessionId = 'timeline-only-question'
    const { container } = renderChatPage({ mode: 'onboarding', fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))

    act(() => {
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          {
            id: 1,
            role: 'strategist',
            content: '',
            timestamp: '10:00:00',
            isLoading: true,
            sseComplete: false,
            toolPermissions: [],
            runTimeline: [
              {
                kind: 'ask_question',
                callId: 'call-timeline-only',
                permission: {
                  callId: 'call-timeline-only',
                  toolName: 'ask_user_question',
                  decision: 'ask',
                  status: 'pending',
                  reason: 'More context is needed.',
                  matchedRule: 'ask-user',
                  arguments: {
                    request_id: 'request-timeline-only',
                    questions: [
                      {
                        question_id: 'question-timeline-only',
                        header: 'Account',
                        question: 'Which timeline account?',
                        multiSelect: false,
                        options: [
                          { label: 'Checking', description: 'Daily spending' },
                          { label: 'Savings', description: 'Cash reserve' },
                        ],
                      },
                    ],
                  },
                },
              },
            ],
          },
        ])
      )
    })

    const dock = await screen.findByTestId('pending-question-dock')
    expect(dock).toHaveTextContent('Which timeline account?')
    expect(dock).toHaveClass('mx-auto', 'max-w-[30rem]')
    expect(dock).not.toHaveClass('max-w-[700px]')
    const timelineItem = container.querySelector('[data-run-timeline-item="ask_question"]')
    expect(timelineItem).toHaveTextContent('Asking 1 question')
    expect(timelineItem).not.toHaveTextContent('Which timeline account?')
    expect(screen.getAllByText('Which timeline account?')).toHaveLength(1)
  })

  it('does not reopen the dock when a stale pending snapshot trails a resolved timeline item', async () => {
    const sessionId = 'resolved-timeline-stale-permission'
    renderChatPage({ mode: 'onboarding', fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))
    const argumentsPayload = {
      questions: [
        {
          question_id: 'question-stable-income',
          header: 'Income',
          question: 'How stable is your income?',
          multiSelect: false,
          options: [
            { label: 'Stable', description: 'Predictable income' },
            { label: 'Variable', description: 'Income changes' },
          ],
        },
      ],
    }

    act(() => {
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          {
            id: 1,
            role: 'strategist',
            content: '',
            timestamp: '10:00:00',
            isLoading: false,
            sseComplete: true,
            toolPermissions: [
              {
                callId: 'call-stable-income',
                toolName: 'ask_user_question',
                decision: 'ask',
                status: 'pending',
                arguments: argumentsPayload,
              },
            ],
            runTimeline: [
              {
                kind: 'ask_question',
                callId: 'call-stable-income',
                permission: {
                  callId: 'call-stable-income',
                  toolName: 'ask_user_question',
                  decision: 'allow',
                  status: 'allowed',
                  arguments: {
                    ...argumentsPayload,
                    answers: { 'question-stable-income': 'Stable' },
                  },
                },
              },
            ],
          },
        ])
      )
    })

    expect(transcriptStore?.getSnapshot(sessionId).messages[0]?.runTimeline?.[0]).toMatchObject({
      kind: 'ask_question',
      permission: { status: 'allowed' },
    })
    expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /Asked 1 question/ })).toBeInTheDocument()
  })

  it('replays resolved question answers as one collapsed timeline disclosure', async () => {
    const { container } = renderChatPage()
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())

    act(() => {
      client()?.emitEnvelope(env(runStarted('run_question_history', 'Add my current account')))
      client()?.emitEnvelope(env(askUserQuestion('run_question_history')))
      client()?.emitEnvelope(env(askUserQuestionResolved('run_question_history')))
      client()?.emitEnvelope(env(askUserQuestionResult('run_question_history')))
      client()?.emitEnvelope(env(runCompleted('run_question_history', 'Account classified.')))
      client()?.replayComplete()
    })

    const disclosure = await screen.findByRole('button', { name: /Asked 1 question/ })
    expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')
    expect(container.querySelectorAll('[data-run-timeline-item="ask_question"]')).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: /Asked 1 question/ })).toHaveLength(1)
    expect(screen.queryByText('How should I classify this account?')).not.toBeInTheDocument()

    fireEvent.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('How should I classify this account?')).toBeVisible()
    expect(screen.getByText('Checking')).toBeVisible()
  })

  it('uses the standalone onboarding introduction instead of standard greeting tasks', async () => {
    renderChatPage({
      mode: 'onboarding',
      fixedSessionId: 'onboarding-session-1',
      onboardingIntro: 'Welcome to your financial setup.',
    })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    act(() => {
      client()?.replayComplete()
    })

    expect(await screen.findByTestId('onboarding-intro')).toHaveTextContent(
      'Welcome to your financial setup.'
    )
    expect(screen.queryByText(/Alex Chen/)).not.toBeInTheDocument()
    expect(screen.queryByText('Shuffle')).not.toBeInTheDocument()
    expect(screen.getByText(/No web sources/)).not.toBeVisible()
    expect(screen.getByLabelText('chat-input')).toBeInTheDocument()
  })

  it('keeps the chat surface visible (no greeting interstitial) while a history session replays', async () => {
    renderChatPage()
    selectSession('session-b')

    await waitFor(() => {
      expect(screen.queryByText(/Alex Chen/)).not.toBeInTheDocument()
    })
    expect(screen.queryByText('Restoring chat history…')).not.toBeInTheDocument()
    expect(screen.getByLabelText('chat-input')).toBeInTheDocument()
  })

  it('sends a user_turn op and shows the optimistic user bubble while processing', async () => {
    renderChatPage()
    sendMessage('first question')

    await waitFor(() => {
      expect(screen.getAllByText('first question').length).toBeGreaterThan(0)
    })
    expect(screen.getByTestId('processing-state')).toHaveTextContent('true')
    expect(opNames()).toContain('user_turn')
  })

  it('renders the committed answer once the run completes over the wire', async () => {
    renderChatPage()
    sendMessage('show me my runway')

    await waitFor(() => {
      expect(screen.getAllByText('show me my runway').length).toBeGreaterThan(0)
    })

    act(() => {
      client()?.emitEnvelope(env(runStarted('run_123', 'show me my runway')))
      client()?.emitEnvelope(env(runCompleted('run_123', 'committed narrative')))
    })

    await waitFor(() => {
      expect(
        screen
          .getAllByTestId('attributed-answer-renderer')
          .some((el) => el.textContent?.includes('committed narrative'))
      ).toBe(true)
    })
    expect(screen.getByTestId('processing-state')).toHaveTextContent('false')
  })

  it('keeps a terminal runtime error in the ordered strategist transcript', async () => {
    const { container } = renderChatPage()
    sendMessage('run a fragile task')

    act(() => {
      client()?.emitEnvelope(env(runStarted('run_failed_inline', 'run a fragile task')))
      client()?.emitEnvelope(env(runFailed('run_failed_inline', 'Provider is unavailable.')))
    })

    await waitFor(() => {
      expect(container.querySelector('[data-run-timeline-item="error"]')).toHaveTextContent(
        'Provider is unavailable.'
      )
    })
    expect(screen.getAllByText('Provider is unavailable.')).toHaveLength(1)
  })

  it('does not interrupt the active run when switching sessions', async () => {
    renderChatPage()
    sendMessage('long task')

    await waitFor(() => {
      expect(screen.getAllByText('long task').length).toBeGreaterThan(0)
    })

    selectSession('session-b')

    // b-no-session-switch-interrupt: switching the view never kills the run.
    expect(opNames()).not.toContain('interrupt')
  })
})
