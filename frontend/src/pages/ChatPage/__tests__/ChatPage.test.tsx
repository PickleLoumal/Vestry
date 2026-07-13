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

vi.mock('../ThinkingBlock', () => ({
  ThinkingBlock: ({ steps, isComplete }: { steps: unknown[]; isComplete: boolean }) => (
    <div data-testid="thinking-block">
      {steps.length}:{String(isComplete)}
    </div>
  ),
}))

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => <div data-testid="gradual-blur" />,
}))

vi.mock('@/components/widgets', () => ({
  StructuredDocumentRenderer: ({ parts }: { parts: Record<string, unknown>[] }) => (
    <div data-testid="structured-document-renderer">
      <div data-testid="structured-document-parts">{JSON.stringify(parts)}</div>
    </div>
  ),
  ReferenceList: ({ facts = [] }: { facts?: { id: string }[] }) => (
    <div data-testid="evidence-panel">{facts.map((f) => f.id).join(',')}</div>
  ),
  Markdown: ({ content }: { content: string }) => (
    <div data-testid="markdown-fallback">{content}</div>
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
  return { motion, AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</> }
})

import { ChatStreamProvider } from '@/components/chat/ChatStreamProvider'
import ChatPage from '../ChatPage'

let storage: Record<string, string> = {}
let queryClient: QueryClient
let seq = 0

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
    "graph": "vestry_langgraph", "input": "${input}", "thread_id": "s", "metadata": {}
  }`)

const runCompleted = (runId: string, text: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_completed", "run_id": "${runId}", "sequence": 3,
    "output": {
      "answer": { "format": "markdown", "text": "${text}", "visibility": "user" },
      "evidence": { "records": [], "provenance": [] },
      "artifacts": [], "usage": null, "duration_ms": 1200
    }
  }`)

const askUserQuestion = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_permission_request", "run_id": "${runId}", "sequence": 2,
    "call_id": "call-question-1", "tool_name": "ask_user_question",
    "arguments": {
      "questions": [{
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

const onboardingDraftUpdated = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "tool_result", "run_id": "${runId}", "sequence": 2,
    "call_id": "call-draft-1", "tool_name": "onboarding_profile_goals_draft_update",
    "status": "success", "summary": "Updated onboarding draft.",
    "output": {"profile_focus": "style"}, "provenance": [], "evidence": [], "artifacts": []
  }`)

const renderChatPage = (props: React.ComponentProps<typeof ChatPage> = {}) =>
  render(
    <QueryClientProvider client={queryClient}>
      <ChatStreamProvider>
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

  it('renders the personalized greeting', () => {
    renderChatPage()
    expect(screen.getByText(/Alex Chen/)).toBeInTheDocument()
    expect(screen.queryByText(/Jiajun/)).not.toBeInTheDocument()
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

  it('renders the deterministic onboarding intro as a centered welcome state', async () => {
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
    expect(screen.queryByRole('button', { name: 'Copy response' })).not.toBeInTheDocument()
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
          .getAllByTestId('structured-document-parts')
          .some((el) => el.textContent?.includes('committed narrative'))
      ).toBe(true)
    })
    expect(screen.getByTestId('processing-state')).toHaveTextContent('false')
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

  it('restores a legacy session transcript via REST when replay reports legacy', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/sessions/session-b/history') {
        return Promise.resolve([
          {
            id: 'hist-1',
            query: 'legacy question',
            created_at: '2026-03-24T00:00:00Z',
            response_summary: 'Legacy answer',
            source_urls: [],
            references: [],
            formulas: {},
            parts: [{ type: 'text', text: 'Legacy answer' }],
            facts: [],
            formula_fact_ids: {},
          },
        ])
      }
      return Promise.resolve([])
    })

    renderChatPage()
    selectSession('session-b')

    act(() => {
      client()?.replayComplete(0, 'legacy')
    })

    await waitFor(() => {
      expect(screen.getAllByText('legacy question').length).toBeGreaterThan(0)
    })
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/sessions/session-b/history')
  })
})
