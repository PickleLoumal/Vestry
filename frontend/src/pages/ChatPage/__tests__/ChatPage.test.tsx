/**
 * ChatPage integration (VES-168 event-sourcing rewrite).
 *
 * The page is now a pure subscriber to the resident transcript store fed by the
 * chat WebSocket. These tests render the page inside a real
 * {@link ChatStreamProvider} with a faked {@link ChatWsClient}, drive runtime
 * events through the store, and assert the rendered transcript.
 *
 * Removed behaviours that must not return:
 *   - abort the previous stream on a new request (server serializes turns)
 *   - abort the active run on session switch (b-no-session-switch-interrupt)
 *   - abort the active run on unmount (F2 — the actor owns the run)
 * Session navigation itself is owned and tested by AppLayout/controller.
 */

import 'fake-indexeddb/auto'
import { readFileSync } from 'node:fs'
import { MemoryRouter } from 'react-router'

import { buildProposalGroup } from '@/components/tool-permission/ToolPermissionCard/fixtures'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification } from '@/shared/api/ws'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MaterializedToolEvidenceSchema } from '@vestry/runtime-contracts'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ToolPermissionCardProps } from '../ToolPermissionCard'
import type { ProposalGroupView } from '../proposals/types'

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

class TestBroadcastChannel {
  private static readonly channels = new Map<string, Set<TestBroadcastChannel>>()
  onmessage: ((event: MessageEvent) => void) | null = null

  constructor(private readonly name: string) {
    const channels = TestBroadcastChannel.channels.get(name) ?? new Set()
    channels.add(this)
    TestBroadcastChannel.channels.set(name, channels)
  }

  postMessage(data: unknown): void {
    for (const channel of TestBroadcastChannel.channels.get(this.name) ?? []) {
      if (channel !== this) channel.onmessage?.({ data } as MessageEvent)
    }
  }

  close(): void {
    TestBroadcastChannel.channels.get(this.name)?.delete(this)
  }

  static reset(): void {
    TestBroadcastChannel.channels.clear()
  }
}

type TestChatFrame = CanonicalChatNotification | RuntimeEnvelope

const routerMocks = vi.hoisted(() => ({ navigate: vi.fn() }))
const authCapabilities = vi.hoisted(() => ({ financialMissions: false }))

vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  useLocation: () => ({ pathname: '/chat', search: '' }),
  useNavigate: () => routerMocks.navigate,
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))
const toastMocks = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))

vi.mock('sonner', () => ({ toast: toastMocks }))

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
  class ChatWsRequestError extends Error {
    code: string
    constructor(code: string, message: string) {
      super(message)
      this.code = code
    }
  }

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
    request = vi.fn(async (request: { method?: string }) => {
      if (request.method === 'turn/start') {
        return {
          turn: {
            id: crypto.randomUUID(),
            items: [],
            itemsView: 'notLoaded',
            status: 'inProgress',
            error: null,
            startedAt: null,
            completedAt: null,
            durationMs: null,
          },
        }
      }
      if (request.method === 'thread/fork') {
        return { thread: { id: crypto.randomUUID() } }
      }
      return {}
    })
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    canonicalSeq = 0
    emitCanonical(notification: CanonicalChatNotification) {
      this.handlers.onCanonicalNotification?.(notification, ++this.canonicalSeq)
      if (notification.type === 'turn/started') this.handlers.onTurnStarted?.(notification)
      if (notification.type === 'turn/completed') this.handlers.onTurnCompleted?.(notification)
      if (notification.type === 'item/started') this.handlers.onItemStarted?.(notification)
      if (notification.type === 'item/completed') this.handlers.onItemCompleted?.(notification)
    }
    emitCanonicals(notifications: CanonicalChatNotification[]) {
      for (const notification of notifications) this.emitCanonical(notification)
    }
    emitFrames(frames: TestChatFrame[]) {
      for (const frame of frames) {
        if ('globalSeq' in frame) this.emitSidecar(frame)
        else this.emitCanonical(frame)
      }
    }
    emitSidecar(envelope: RuntimeEnvelope) {
      this.handlers.onSidecarEnvelope?.(envelope)
    }
    replayComplete(seq = 0) {
      return this.handlers.onReplayComplete?.(seq)
    }
  }
  return { ChatWsRequestError, FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsRequestError: wsMocks.ChatWsRequestError,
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
      timezone: 'Asia/Hong_Kong',
      avatarUrl: null,
      isAdmin: false,
      expiresInSeconds: 3600,
      capabilities: authCapabilities,
    },
  }),
}))

vi.mock('../ChatInput', () => ({
  ChatInput: ({
    input,
    setInput,
    handleSend,
    isProcessing,
    financialMission,
  }: {
    input: string
    setInput: (value: string) => void
    handleSend: () => void
    isProcessing: boolean
    financialMission?: { id: string } | null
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
      {financialMission ? (
        <span data-testid="chat-input-mission">{financialMission.id}</span>
      ) : null}
    </div>
  ),
}))

vi.mock('../TranscriptRow', () => ({
  TranscriptRow: ({ msg }: { msg: { id: number; content: string } }) => (
    <div data-testid={`message-${msg.id}`}>{msg.content}</div>
  ),
  SteeringUserMessageBubble: ({ item }: { item: { content: string } }) => (
    <div data-testid="steering-user-message">{item.content}</div>
  ),
}))

vi.mock('../ToolPermissionCard', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../ToolPermissionCard')>()
  return {
    ...actual,
    ToolPermissionCard: (props: ToolPermissionCardProps) => {
      if (!props.proposalGroup) return <actual.ToolPermissionCard {...props} />
      return (
        <>
          <div data-testid={`proposal-card-${props.messageId}`}>{props.proposalGroup.title}</div>
          {props.decisionContainer && props.proposalGroup.status === 'pending'
            ? createPortal(
                <button type="button" data-testid={`proposal-action-${props.messageId}`}>
                  {props.proposalGroup.kind}
                </button>,
                props.decisionContainer
              )
            : null}
        </>
      )
    },
  }
})

vi.mock('../ThinkingBlock', async () => {
  const actual = await vi.importActual<typeof import('../ThinkingBlock')>('../ThinkingBlock')
  const { RunActivityTimeline } = await import('../RunActivityTimeline')
  return {
    ...actual,
    ThinkingBlock: ({
      steps = [],
      runTimeline = [],
      renderRunItem,
      isComplete,
    }: React.ComponentProps<typeof actual.ThinkingBlock>) => (
      <div data-testid="thinking-block">
        {steps.length + runTimeline.length}:{String(isComplete)}
        <RunActivityTimeline
          items={runTimeline}
          active={!isComplete}
          renderItem={renderRunItem ?? (() => null)}
        />
      </div>
    ),
  }
})

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => <div data-testid="gradual-blur" />,
}))

vi.mock('@/components/widgets', () => ({
  pendingAnswerItemId: (messageId: number) => `pending:${messageId}`,
  isPendingAnswerItemId: (itemId: string) => itemId.startsWith('pending:'),
  AttributedAnswerRenderer: ({
    source,
    renderProposalRef,
  }: {
    renderProposalRef?: (id: string) => ReactNode
    source:
      | { kind: 'preview'; markdown: string }
      | {
          kind: 'canonical'
          document: { plain_text: string; blocks?: Array<{ type: string; group_id?: string }> }
          attribution: { graph_id: string }
        }
  }) => (
    <div
      data-testid="attributed-answer-renderer"
      data-graph-id={source.kind === 'canonical' ? source.attribution.graph_id : undefined}
    >
      {source.kind === 'canonical' ? source.document.plain_text : source.markdown}
      {source.kind === 'canonical'
        ? source.document.blocks?.map((block, index) =>
            block.type === 'proposal_ref' && block.group_id ? (
              <div key={index}>{renderProposalRef?.(block.group_id)}</div>
            ) : null
          )
        : null}
    </div>
  ),
  FormulaAccordion: ({ formulas }: { formulas: Record<string, string> }) => (
    <div data-testid="formula-accordion">{Object.keys(formulas).join(',')}</div>
  ),
}))

vi.mock('framer-motion', async (importOriginal) => ({
  ...(await importOriginal<typeof import('framer-motion')>()),
  useReducedMotion: () => true,
}))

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
const sentOps = () => client()?.request.mock.calls.map((c) => c[0]) ?? []
const opNames = () => sentOps().map((op) => (op as { method?: string }).method)
const turnWire = (
  runId: string,
  status: 'inProgress' | 'completed' | 'failed',
  error: Record<string, unknown> | null = null
) => ({
  id: runId,
  items: [],
  itemsView: 'notLoaded' as const,
  error,
  status,
  startedAt: null,
  completedAt: null,
  durationMs: null,
})

const turnStarted = (runId: string, input: string, threadId = 's'): CanonicalChatNotification[] => [
  { type: 'turn/started', threadId, turn: turnWire(runId, 'inProgress') },
  {
    type: 'item/started',
    threadId,
    turnId: runId,
    startedAtMs: 0,
    item: {
      type: 'userMessage',
      id: `${runId}:user`,
      clientId: null,
      content: [{ type: 'text', text: input }],
    },
  },
]

const answerCompleted = (runId: string, text: string): TestChatFrame[] => {
  const answer = attributedAnswerFixture(text, { runId, sessionId: client()!.connect.mock.calls[0][0] as string })
  const item = {
    type: 'agentMessage' as const,
    id: `${runId}:assistant`,
    text,
    phase: 'final_answer' as const,
    memoryCitation: null,
  }
  return [
    { type: 'item/started', threadId: 's', turnId: runId, startedAtMs: 1, item },
    { type: 'item/completed', threadId: 's', turnId: runId, completedAtMs: 2, item },
    env({
      event: 'answer_document',
      run_id: runId,
      sequence: 2,
      node: null,
      document: answer.document,
      attribution: answer.attribution,
      final_response_identity: {
        response_id: `response-${runId}`,
        item_id: `${runId}:assistant`,
        output_index: 0,
        provider_turn: 0,
        phase: 'final_answer',
      },
    }),
    { type: 'turn/completed', threadId: 's', turn: turnWire(runId, 'completed') },
  ]
}

const turnFailed = (runId: string, message: string): CanonicalChatNotification[] => {
  const error = { message, codexErrorInfo: null, additionalDetails: null }
  return [
    { type: 'error', threadId: 's', turnId: runId, error, willRetry: false },
    { type: 'turn/completed', threadId: 's', turn: turnWire(runId, 'failed', error) },
  ]
}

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

const financialMissionUpdated = (runId: string, sessionId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "financial_mission_updated", "run_id": "${runId}", "sequence": 1,
    "cause_call_id": "call-mission-1",
    "mission": {
      "mission": {
        "id": "mission-1", "user_id": "user-1", "ledger_id": "ledger-1",
        "origin_session_id": "${sessionId}", "objective": "Review duplicate transactions",
        "status": "active", "version": 1, "acceptance_clauses": [],
        "outcome_evaluation_plan": { "schema_version": 1, "method": "all_clauses", "clause_ids": [] },
        "active_ledger_revision": 1, "token_budget": null, "tokens_used": 10,
        "deadline_at": null, "created_at": "2026-09-01T00:00:00Z",
        "updated_at": "2026-09-01T00:00:01Z", "completed_at": null
      },
      "nodes": [], "edges": [], "resources": []
    }
  }`)

const toolPermissionRequested = (
  runId: string,
  callId = 'call-delete-transaction'
): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_permission_request", "run_id": "${runId}", "sequence": 2,
    "call_id": "${callId}", "tool_name": "dream_profile_commit",
    "display": {
      "schema_version": 2, "user_facing_name": "Update personal profile", "group": "profile",
      "collapse_kind": "default", "result_kind": "approval",
      "transparent_wrapper": false, "render_grouped": false, "hidden": false,
      "state": "pending", "capability_kind": "action", "interaction_kind": "permission",
      "activity_surface": "work", "result_surface": "interaction"
    },
    "arguments": {
      "base_revision_id": "revision-1",
      "evidence_refs": ["financial_position.savings_rate_percent"],
      "operations": [{"op": "replace", "path": "/financial_position"}],
      "snapshot_id": "snapshot-1"
    },
    "reason": "This tool can modify state and requires approval before execution.",
    "matched_rule": "mutating-tool"
  }`)

const toolPermissionResolved = (
  runId: string,
  callId = 'call-delete-transaction',
  decision: 'allow' | 'deny' = 'allow'
): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_permission_resolved", "run_id": "${runId}", "sequence": 3,
    "call_id": "${callId}", "tool_name": "dream_profile_commit",
    "display": {
      "schema_version": 2, "user_facing_name": "Update personal profile", "group": "profile",
      "collapse_kind": "default", "result_kind": "approval",
      "transparent_wrapper": false, "render_grouped": false, "hidden": false,
      "state": "${decision}", "capability_kind": "action", "interaction_kind": "permission",
      "activity_surface": "work", "result_surface": "interaction"
    },
    "decision": "${decision}", "reason": "User decision.", "matched_rule": "user-decision"
  }`)

const toolCompleted = (
  runId: string,
  callId: string,
  toolName: string
): CanonicalChatNotification => ({
  type: 'item/completed',
  threadId: 's',
  turnId: runId,
  completedAtMs: 3,
  item: {
    type: 'dynamicToolCall',
    id: callId,
    namespace: null,
    tool: toolName,
    arguments: {},
    status: 'completed',
    contentItems: [{ type: 'inputText', text: 'Completed' }],
    success: true,
    durationMs: 5,
  },
})

const renderChatPage = (props: React.ComponentProps<typeof ChatPage> = {}) =>
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <ChatStreamProvider>
          <StoreProbe />
          <ChatPage {...props} />
        </ChatStreamProvider>
      </MemoryRouter>
    </QueryClientProvider>
  )

const sendMessage = (message: string) => {
  fireEvent.change(screen.getByLabelText('chat-input'), { target: { value: message } })
  fireEvent.click(screen.getByRole('button', { name: 'send' }))
}

const completeInitialReplay = async (): Promise<void> => {
  await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
  await act(async () => {
    await client()?.replayComplete()
  })
}

describe('ChatPage (event-sourced)', () => {
  beforeEach(() => {
    authCapabilities.financialMissions = false
    TestBroadcastChannel.reset()
    vi.stubGlobal('BroadcastChannel', TestBroadcastChannel)
    Object.defineProperty(navigator, 'locks', {
      configurable: true,
      value: {
        request: async <T,>(
          _name: string,
          optionsOrCallback: LockOptions | (() => Promise<T> | T),
          maybeCallback?: () => Promise<T> | T
        ): Promise<T> => {
          const callback =
            typeof optionsOrCallback === 'function' ? optionsOrCallback : maybeCallback
          if (!callback) throw new TypeError('Missing lock callback')
          return (callback as (lock: Lock) => Promise<T> | T)({
            name: _name,
            mode: 'exclusive',
          })
        },
      },
    })
    storage = {}
    seq = 0
    wsMocks.FakeChatWsClient.latest = null
    transcriptStore = null
    vi.stubGlobal('matchMedia', (media: string) => ({
      matches: true,
      media,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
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
    toastMocks.error.mockReset()
    toastMocks.success.mockReset()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('renders an actionable empty-state prompt', () => {
    renderChatPage()
    expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument()
  })

  it('docks every proposal kind once and ignores older copies after history hydration', async () => {
    const sessionId = 'proposal-dock-session'
    const { container } = renderChatPage({ fixedSessionId: sessionId })
    await completeInitialReplay()
    const message = (
      id: number,
      kind: string,
      groupId: string,
      version = 3,
      status = 'pending'
    ) => {
      const group: ProposalGroupView = {
        ...buildProposalGroup(['Fixed Expenses']),
        group_id: groupId,
        kind,
        version,
        status,
      }
      const answer = attributedAnswerFixture('Review', { sessionId, runId: `run-${id}` })
      answer.document.blocks = [
        { type: 'proposal_ref', block_id: `proposal-${id}`, group_id: groupId },
      ]
      return {
        id,
        role: 'strategist' as const,
        timestamp: '10:00:00',
        content: 'Review',
        answerItemId: `answer-${id}`,
        streamComplete: true,
        ...answer,
        proposalGroups: [group],
      }
    }
    const history = [
      message(1, 'category_change', 'category'),
      message(2, 'subscription_change', 'subscription'),
      message(3, 'budget_plan', 'budget'),
      message(4, 'future_proposal_kind', 'future'),
      message(5, 'category_change', 'category', 4),
    ]
    act(() => transcriptStore?.dispatch(sessionId, chatPageActions.replaceHistory(history)))
    const dock = screen.getByTestId('proposal-decision-dock')
    expect(dock.parentElement).toHaveClass('absolute', 'bottom-full', 'pointer-events-none')
    expect(dock).toHaveClass('pointer-events-auto', 'max-h-[40vh]', 'overflow-y-auto')
    expect(container.querySelector('[data-chat-scroll-container]')).not.toContainElement(dock)
    expect(dock.querySelectorAll('button')).toHaveLength(4)
    expect(screen.queryByTestId('proposal-action-1')).not.toBeInTheDocument()
    for (const id of [2, 3, 4, 5])
      expect(dock).toContainElement(screen.getByTestId(`proposal-action-${id}`))
    expect(container.querySelector('[data-chat-message-role="strategist"]')).not.toContainElement(
      dock
    )
    expect(
      Boolean(
        dock.compareDocumentPosition(screen.getByLabelText('chat-input')) &
          Node.DOCUMENT_POSITION_FOLLOWING
      )
    ).toBe(true)
    act(() =>
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          ...history,
          message(6, 'category_change', 'category', 5, 'approved'),
        ])
      )
    )
    expect(screen.queryByTestId('proposal-action-5')).not.toBeInTheDocument()
    expect(dock.querySelectorAll('button')).toHaveLength(3)
    act(() => transcriptStore?.dispatch(sessionId, chatPageActions.replaceHistory([])))
    expect(screen.getByTestId('proposal-decision-dock')).toBeEmptyDOMElement()
  })

  it('does not revisit unchanged history while typing in a long conversation', async () => {
    const sessionId = 'typing-performance-session'
    const { container } = renderChatPage({ fixedSessionId: sessionId })
    await completeInitialReplay()
    const history = Array.from({ length: 100 }, (_, id) => ({
      id,
      role: 'user' as const,
      content: `Historical message ${id}`,
      timestamp: '10:00:00',
    }))
    act(() => transcriptStore?.dispatch(sessionId, chatPageActions.replaceHistory(history)))
    const firstRow = container.querySelector('[data-chat-message-role]')
    const map = vi.spyOn(history, 'map')
    const flatMap = vi.spyOn(history, 'flatMap')
    const some = vi.spyOn(history, 'some')
    for (let index = 1; index <= 10; index += 1) {
      fireEvent.change(screen.getByLabelText('chat-input'), {
        target: { value: 'Draft text'.slice(0, index) },
      })
    }
    expect(screen.getByLabelText('chat-input')).toHaveValue('Draft text')
    expect(container.querySelector('[data-chat-message-role]')).toBe(firstRow)
    expect({
      map: map.mock.calls.length,
      flatMap: flatMap.mock.calls.length,
      some: some.mock.calls.length,
    }).toEqual({ map: 0, flatMap: 0, some: 0 })
    act(() =>
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.appendUserMessage({
          id: 100,
          role: 'user',
          content: 'New message still appears',
          timestamp: '10:01:00',
        })
      )
    )
    expect(screen.getByText('New message still appears')).toBeInTheDocument()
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
            streamComplete: true,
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

  it('keeps the transcript fade and Chat background when opening and closing Artifacts', async () => {
    const { container } = renderChatPage()
    const style = document.createElement('style')
    style.textContent = readFileSync('src/components/chat-workspace/workspaceChrome.css', 'utf8')
    container.appendChild(style)
    expect(container.querySelector('[data-chat-workspace-toolbar]')).toBeNull()
    await completeInitialReplay()
    expect(screen.queryByRole('button', { name: 'Environment and sources' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Open side panel' })).toBeNull()
    sendMessage('Show supporting evidence')

    await waitFor(() => {
      expect(screen.getAllByText('Show supporting evidence').length).toBeGreaterThan(0)
    })
    expect(screen.queryByRole('button', { name: 'Chat view menu' })).not.toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Transcript view' })).not.toBeInTheDocument()
    const fade = container.querySelector('.cw-chat-top-fade')!
    const fadeStyle = getComputedStyle(fade)
    expect(fadeStyle.opacity).toBe('1')
    expect(fadeStyle.height).toBe('16px')
    expect(fadeStyle.pointerEvents).toBe('none')
    expect(fadeStyle.backgroundImage).toContain('linear-gradient')
    expect(fade.closest('[data-chat-workspace-toolbar]')).toBeNull()
    expect(fade.parentElement).toContainElement(
      container.querySelector('[data-chat-scroll-container]') as HTMLElement
    )
    expect(screen.getByRole('button', { name: 'Environment and sources' })).toBeVisible()
    const toggle = screen.getByRole('button', { name: 'Open side panel' })
    fireEvent.click(toggle)
    expect(container.querySelector('.cw-chat-top-fade')).toBe(fade)
    expect(getComputedStyle(fade).opacity).toBe('1')
    expect(screen.getByRole('complementary', { name: 'Artifacts' })).toBeInTheDocument()
    expect(screen.getAllByText('Show supporting evidence').length).toBeGreaterThan(0)
    expect(screen.getByTestId('chat-page-surface')).toHaveClass('bg-background')
    expect(screen.getByTestId('chat-main-surface')).toHaveClass('bg-background')
    fireEvent.click(toggle)
    expect(container.querySelector('.cw-chat-top-fade')).toBe(fade)
    expect(getComputedStyle(fade).opacity).toBe('1')
    expect(screen.queryByRole('complementary', { name: 'Artifacts' })).not.toBeInTheDocument()
    expect(screen.getByTestId('chat-page-surface')).toHaveClass('bg-background')
  })

  it('passes the owning message evidence to the pending question dock', async () => {
    const sessionId = 'question-evidence-session'
    renderChatPage({ fixedSessionId: sessionId })
    await completeInitialReplay()
    const evidence = MaterializedToolEvidenceSchema.parse({
      model_ref: 'v179',
      handle: {
        alias: `e_${'a'.repeat(20)}`,
        evidence_id: 'ev_gap',
        display_value: '89,672.96 HKD',
      },
      item: {
        evidence_id: 'ev_gap',
        origin_run_id: 'run-question',
        origin_call_id: 'call-gap',
        tool_name: 'analysis_exec',
        source: 'calc',
        kind: 'calculation',
        label: 'Savings gap',
        display_value: '89,672.96 HKD',
        source_revision: 'ledger:42',
        locator: 'savings.gap',
        captured_at: null,
        source_span_ids: ['es_gap'],
        metadata: {},
      },
    })
    act(() =>
      transcriptStore?.dispatch(
        sessionId,
        chatPageActions.replaceHistory([
          {
            id: 42,
            role: 'strategist',
            content: '',
            timestamp: '11:43:00',
            isLoading: true,
            streamComplete: false,
            liveEvidence: [evidence],
            toolPermissions: [
              {
                callId: 'question-evidence',
                toolName: 'ask_user_question',
                decision: 'ask',
                status: 'pending',
                arguments: {
                  questions: [
                    {
                      question_id: 'timeframe',
                      header: 'Timeframe',
                      question: 'Close the [89,672.96 HKD](value:v179) gap?',
                      options: [
                        { label: 'Two years', description: 'Gradually' },
                        { label: 'One year', description: 'Quickly' },
                      ],
                    },
                  ],
                },
              },
            ],
          },
        ])
      )
    )
    const dock = screen.getByTestId('pending-question-dock')
    expect(dock).not.toHaveTextContent('value:v179')
    expect(dock.querySelector('[data-evidence-id="ev_gap"]')).toHaveTextContent('89,672.96 HKD')
  })

  it('docks a live pending question once and adds its compact timeline event after resolution', async () => {
    const { container } = renderChatPage()
    await completeInitialReplay()
    sendMessage('Add my current account')

    act(() => {
      client()?.emitCanonicals(turnStarted('run_question_inline', 'Add my current account'))
      client()?.emitSidecar(env(askUserQuestion('run_question_inline')))
    })

    await waitFor(() => {
      expect(screen.getByTestId('pending-question-dock')).toHaveTextContent(
        'How should I classify this account?'
      )
    })
    const timelineItem = container.querySelector('[data-run-timeline-item="ask_question"]')
    expect(timelineItem).toBeNull()
    const dock = screen.getByTestId('pending-question-dock')
    expect(dock).toHaveClass('mx-auto', 'max-w-[700px]')
    const composerInput = screen.getByLabelText('chat-input')
    expect(
      Boolean(dock.compareDocumentPosition(composerInput) & Node.DOCUMENT_POSITION_FOLLOWING)
    ).toBe(true)
    expect(
      screen.getByTestId('proposal-decision-dock').parentElement?.nextElementSibling
    ).toContainElement(composerInput)
    expect(screen.getAllByText('How should I classify this account?')).toHaveLength(1)

    fireEvent.click(screen.getByText('Checking'))
    fireEvent.click(screen.getByRole('button', { name: /Continue/ }))

    await waitFor(() =>
      expect(sentOps()).toContainEqual(
        expect.objectContaining({
          method: 'vestry/toolPermission/resolve',
          params: {
            callId: 'call-question-1',
            approved: true,
            answers: { 'question-account': 'Checking' },
          },
        })
      )
    )
    expect(
      sentOps().find(
        (op) =>
          (op as { method?: string }).method === 'vestry/toolPermission/resolve' &&
          (op as { params?: { callId?: string } }).params?.callId === 'call-question-1'
      )
    ).not.toHaveProperty('params.requestId')
    expect(screen.getByTestId('pending-question-dock')).not.toBeVisible()
    act(() => {
      client()?.emitSidecar(env(askUserQuestionResolved('run_question_inline')))
      client()?.emitCanonical(
        toolCompleted('run_question_inline', 'call-question-1', 'ask_user_question')
      )
    })
    await waitFor(() =>
      expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    )
    await waitFor(() => {
      expect(container.querySelectorAll('[data-run-timeline-item="ask_question"]')).toHaveLength(0)
      expect(container.querySelectorAll('[data-run-timeline-item="tool"]')).toHaveLength(1)
    })
    expect(screen.getAllByRole('button', { name: /Asked 1 question/ })).toHaveLength(1)
  })

  it.each([
    { action: 'submit', buttonName: /Continue/ },
    { action: 'skip', buttonName: /Skip/ },
  ])(
    'hides the question immediately while $action acknowledgement is pending',
    async ({ action, buttonName }) => {
      renderChatPage()
      await completeInitialReplay()
      sendMessage(`Question ${action}`)
      const runId = `run-question-hidden-${action}`
      act(() => {
        client()?.emitCanonicals(turnStarted(runId, `Question ${action}`))
        client()?.emitSidecar(env(askUserQuestion(runId)))
      })
      const dock = await screen.findByTestId('pending-question-dock')
      if (action === 'submit') fireEvent.click(screen.getByText('Checking'))
      let acknowledge!: () => void
      const acknowledgement = new Promise<void>((resolve) => {
        acknowledge = resolve
      })
      client()?.request.mockImplementationOnce(async () => {
        await acknowledgement
        return {}
      })
      fireEvent.click(screen.getByRole('button', { name: buttonName }))
      expect(dock).not.toBeVisible()
      expect(screen.queryByRole('region', { name: 'questions' })).not.toBeInTheDocument()
      await act(async () => acknowledge())
      expect(dock).not.toBeVisible()
      act(() => {
        client()?.emitSidecar(env(askUserQuestionResolved(runId)))
        client()?.emitCanonical(toolCompleted(runId, 'call-question-1', 'ask_user_question'))
      })
      await waitFor(() =>
        expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
      )
    }
  )

  it('removes an unresolved question dock when its turn becomes terminal', async () => {
    renderChatPage()
    await completeInitialReplay()
    sendMessage('Ask before continuing')

    act(() => {
      client()?.emitCanonicals(turnStarted('run_orphaned_question', 'Ask before continuing'))
      client()?.emitSidecar(env(askUserQuestion('run_orphaned_question')))
    })
    await screen.findByTestId('pending-question-dock')

    act(() => {
      client()?.emitCanonical({
        type: 'turn/completed',
        threadId: 's',
        turn: turnWire('run_orphaned_question', 'interrupted'),
      })
    })

    await waitFor(() =>
      expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    )
  })

  it('does not show a previous turn Mission step beside the current question', async () => {
    authCapabilities.financialMissions = true
    const sessionId = 'mission-turn-ownership-session'
    renderChatPage({ fixedSessionId: sessionId })
    await completeInitialReplay()

    act(() => {
      client()?.emitCanonicals(turnStarted('run-previous-mission', 'Run a mission', sessionId))
      client()?.emitSidecar(env(financialMissionUpdated('run-previous-mission', sessionId)))
    })
    await waitFor(() =>
      expect(screen.getByTestId('chat-input-mission')).toHaveTextContent('mission-1')
    )
    act(() => {
      client()?.emitCanonical({
        type: 'turn/completed',
        threadId: sessionId,
        turn: turnWire('run-previous-mission', 'completed'),
      })
      client()?.emitCanonicals(turnStarted('run-current-question', 'Review duplicates', sessionId))
      client()?.emitSidecar(env(askUserQuestion('run-current-question')))
    })

    const dock = await screen.findByTestId('pending-question-dock')
    expect(screen.queryByTestId('chat-input-mission')).not.toBeInTheDocument()
    expect(dock).toHaveClass('mb-2')
    expect(dock).not.toHaveClass('mb-14')
  })

  it('stacks a current-turn question card above its Mission step pill', async () => {
    authCapabilities.financialMissions = true
    const sessionId = 'mission-question-stack-session'
    renderChatPage({ fixedSessionId: sessionId })
    await completeInitialReplay()

    act(() => {
      client()?.emitCanonicals(turnStarted('run-mission-question', 'Review duplicates', sessionId))
      client()?.emitSidecar(env(financialMissionUpdated('run-mission-question', sessionId)))
      client()?.emitSidecar(env(askUserQuestion('run-mission-question')))
    })

    const dock = await screen.findByTestId('pending-question-dock')
    expect(screen.getByTestId('chat-input-mission')).toHaveTextContent('mission-1')
    expect(dock).toHaveClass('mb-14')
    expect(dock).not.toHaveClass('mb-2')
  })

  it.each([
    { action: 'submit' as const, buttonName: /Continue/, toastTitle: 'Could not submit answers' },
    {
      action: 'skip' as const,
      buttonName: /Skip/,
      toastTitle: 'Could not skip these questions',
    },
  ])(
    'keeps question input and controls intact when $action RPC rejects',
    async ({ action, buttonName, toastTitle }) => {
      renderChatPage()
      await completeInitialReplay()
      sendMessage(`Question rejection ${action}`)
      const runId = `run-question-reject-${action}`
      act(() => {
        client()?.emitCanonicals(turnStarted(runId, `Question rejection ${action}`))
        client()?.emitSidecar(env(askUserQuestion(runId)))
      })
      const dock = await screen.findByTestId('pending-question-dock')
      if (action === 'submit') fireEvent.click(screen.getByText('Checking'))

      client()?.request.mockRejectedValueOnce(new Error(`question ${action} RPC failed`))
      const unhandledRejection = vi.fn()
      window.addEventListener('unhandledrejection', unhandledRejection)
      fireEvent.click(screen.getByRole('button', { name: buttonName }))

      await waitFor(() =>
        expect(toastMocks.error).toHaveBeenCalledWith(toastTitle, {
          description: `question ${action} RPC failed`,
        })
      )
      expect(screen.getByTestId('pending-question-dock')).toBe(dock)
      expect(dock).toBeVisible()
      expect(screen.getByRole('button', { name: /Skip/ })).toBeEnabled()
      if (action === 'submit') {
        expect(screen.getByText('Checking').closest('label')?.querySelector('input')).toBeChecked()
        expect(screen.getByRole('button', { name: /Continue/ })).toBeEnabled()
      }
      expect(unhandledRejection).not.toHaveBeenCalled()
      window.removeEventListener('unhandledrejection', unhandledRejection)
    }
  )

  it('docks a pending tool permission above the composer instead of inside the work timeline', async () => {
    const { container } = renderChatPage()
    await completeInitialReplay()
    sendMessage('Update my profile')
    act(() => {
      client()?.emitCanonicals(turnStarted('run_tool_permission', 'Update my profile'))
      client()?.emitSidecar(env(toolPermissionRequested('run_tool_permission')))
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
    expect(container.querySelector('[data-run-timeline-item="permission"]')).toHaveTextContent(
      'Authorizing Dream profile commit'
    )
    expect(
      screen.getAllByText('Vestry Agent would like to update your personal profile.')
    ).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))

    await waitFor(() =>
      expect(sentOps()).toContainEqual(
        expect.objectContaining({
          method: 'vestry/toolPermission/resolve',
          params: { callId: 'call-delete-transaction', approved: true },
        })
      )
    )
    expect(screen.getByTestId('pending-tool-permission-dock')).toBe(dock)
    expect(screen.queryByText('Authorized')).not.toBeInTheDocument()
    act(() => {
      client()?.emitSidecar(env(toolPermissionResolved('run_tool_permission')))
    })
    await waitFor(() =>
      expect(screen.queryByTestId('pending-tool-permission-dock')).not.toBeInTheDocument()
    )
    expect(container.querySelector('[data-run-timeline-item="permission"]')).toHaveTextContent(
      'Authorized Dream profile commit'
    )
  })

  it('uses a canonical permission resolution that arrives before the RPC acknowledgement', async () => {
    const { container } = renderChatPage()
    await completeInitialReplay()
    sendMessage('Update my profile before ack')
    act(() => {
      client()?.emitCanonicals(
        turnStarted('run_tool_permission_early', 'Update my profile before ack')
      )
      client()?.emitSidecar(
        env(toolPermissionRequested('run_tool_permission_early', 'call-permission-early'))
      )
    })
    await screen.findByTestId('pending-tool-permission-dock')

    let resolveAcknowledgement: (() => void) | null = null
    const acknowledgement = new Promise<void>((resolve) => {
      resolveAcknowledgement = resolve
    })
    client()?.request.mockImplementationOnce(async () => {
      await acknowledgement
      return {}
    })

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))

    await waitFor(() =>
      expect(sentOps()).toContainEqual(
        expect.objectContaining({
          method: 'vestry/toolPermission/resolve',
          params: { callId: 'call-permission-early', approved: true },
        })
      )
    )
    act(() => {
      client()?.emitSidecar(
        env(toolPermissionResolved('run_tool_permission_early', 'call-permission-early'))
      )
    })

    await waitFor(() =>
      expect(screen.queryByTestId('pending-tool-permission-dock')).not.toBeInTheDocument()
    )
    expect(container.querySelector('[data-run-timeline-item="permission"]')).toHaveTextContent(
      'Authorized Dream profile commit'
    )
    await act(async () => resolveAcknowledgement?.())
    expect(container.querySelector('[data-run-timeline-item="permission"]')).toHaveTextContent(
      'Authorized Dream profile commit'
    )
  })

  it.each([
    { approved: true, buttonName: 'Authorize', toastTitle: 'Could not authorize this action' },
    { approved: false, buttonName: 'Decline', toastTitle: 'Could not decline this action' },
  ])(
    'keeps the permission dock pending when $buttonName RPC rejects',
    async ({ approved, buttonName, toastTitle }) => {
      const sessionId = `permission-reject-${String(approved)}`
      renderChatPage({ fixedSessionId: sessionId })
      await waitFor(() => expect(client()?.connect).toHaveBeenCalledWith(sessionId, 0))
      await act(async () => {
        await client()?.replayComplete()
      })
      const request = toolPermissionRequested(
        'run-permission-reject', `call-permission-reject-${String(approved)}`
      )
      if (request.event !== 'tool_permission_request') throw new Error('Invalid permission fixture')
      const permission = {
        callId: `call-permission-reject-${String(approved)}`,
        display: request.display,
        toolName: 'dream_profile_commit',
        decision: 'ask' as const,
        status: 'pending' as const,
        reason: 'Approval required.',
        matchedRule: 'mutating-tool',
        arguments: { snapshot_id: 'snapshot-rejection' },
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
              streamComplete: false,
              toolPermissions: [permission],
              runTimeline: [{ kind: 'permission', callId: permission.callId, permission }],
            },
          ])
        )
      })
      const dock = await screen.findByTestId('pending-tool-permission-dock')
      client()?.request.mockRejectedValueOnce(new Error('permission RPC failed'))
      const unhandledRejection = vi.fn()
      window.addEventListener('unhandledrejection', unhandledRejection)

      fireEvent.click(screen.getByRole('button', { name: buttonName }))

      await waitFor(() =>
        expect(toastMocks.error).toHaveBeenCalledWith(toastTitle, {
          description: 'permission RPC failed',
        })
      )
      expect(screen.getByTestId('pending-tool-permission-dock')).toBe(dock)
      expect(screen.getByRole('button', { name: buttonName })).toBeEnabled()
      expect(screen.queryByText(approved ? 'Authorized' : 'Declined')).not.toBeInTheDocument()
      expect(unhandledRejection).not.toHaveBeenCalled()
      expect(
        transcriptStore?.getSnapshot(sessionId).messages[0]?.toolPermissions?.[0]
      ).toMatchObject({ status: 'pending' })
      window.removeEventListener('unhandledrejection', unhandledRejection)
    }
  )

  it('replays a resolved question as one collapsed timeline disclosure', async () => {
    const { container } = renderChatPage()
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())

    await act(async () => {
      client()?.emitCanonicals(turnStarted('run_question_history', 'Add my current account'))
      client()?.emitSidecar(env(askUserQuestion('run_question_history')))
      client()?.emitSidecar(env(askUserQuestionResolved('run_question_history')))
      client()?.emitCanonical(
        toolCompleted('run_question_history', 'call-question-1', 'ask_user_question')
      )
      client()?.emitFrames(answerCompleted('run_question_history', 'Account classified.'))
      await client()?.replayComplete()
    })

    const disclosure = await screen.findByRole('button', { name: /Asked 1 question/ })
    expect(screen.queryByTestId('pending-question-dock')).not.toBeInTheDocument()
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')
    expect(container.querySelectorAll('[data-run-timeline-item="ask_question"]')).toHaveLength(0)
    expect(container.querySelectorAll('[data-run-timeline-item="tool"]')).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: /Asked 1 question/ })).toHaveLength(1)
    expect(screen.queryByText('How should I classify this account?')).not.toBeInTheDocument()

    fireEvent.click(disclosure)

    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Asked 1 question/ })).toHaveAttribute(
        'aria-expanded',
        'true'
      )
    )
    expect(screen.getByText('How should I classify this account?')).toBeVisible()
  })

  it('keeps the chat surface visible (no greeting interstitial) while a history session replays', async () => {
    renderChatPage({ fixedSessionId: 'session-b' })

    await waitFor(() => {
      expect(screen.queryByText(/Alex Chen/)).not.toBeInTheDocument()
    })
    expect(screen.queryByText('Restoring chat history…')).not.toBeInTheDocument()
    expect(screen.getByLabelText('chat-input')).toBeInTheDocument()
  })

  it('removes the history spinner as soon as usable transcript rows exist during replay', async () => {
    const sessionId = 'partial-history'
    renderChatPage({ fixedSessionId: sessionId })
    await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
    expect(screen.getByLabelText('Loading')).toBeInTheDocument()
    act(() => transcriptStore?.dispatch(sessionId, chatPageActions.replaceHistory([
      { id: 1, role: 'user', content: 'Previously loaded question', timestamp: '10:00:00' },
    ])))
    expect(screen.getByText('Previously loaded question')).toBeInTheDocument()
    expect(screen.queryByLabelText('Loading')).not.toBeInTheDocument()
  })

  it('sends turn/start and shows the optimistic user bubble while processing', async () => {
    renderChatPage()
    await completeInitialReplay()
    sendMessage('first question')

    await waitFor(() => {
      expect(screen.getAllByText('first question').length).toBeGreaterThan(0)
    })
    expect(screen.getByTestId('processing-state')).toHaveTextContent('true')
    expect(opNames()).toContain('turn/start')
  })

  it('renders the committed answer once the run completes over the wire', async () => {
    renderChatPage()
    await completeInitialReplay()
    sendMessage('show me my runway')

    await waitFor(() => {
      expect(screen.getAllByText('show me my runway').length).toBeGreaterThan(0)
    })

    act(() => {
      client()?.emitCanonicals(turnStarted('run_123', 'show me my runway'))
      client()?.emitFrames(answerCompleted('run_123', 'committed narrative'))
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
    await completeInitialReplay()
    sendMessage('run a fragile task')

    act(() => {
      client()?.emitCanonicals(turnStarted('run_failed_inline', 'run a fragile task'))
      client()?.emitCanonicals(turnFailed('run_failed_inline', 'Provider is unavailable.'))
    })

    await waitFor(() => {
      expect(container.querySelector('[data-run-timeline-item="error"]')).toHaveTextContent(
        'Provider is unavailable.'
      )
    })
    expect(screen.getAllByText('Provider is unavailable.')).toHaveLength(1)
  })
})
