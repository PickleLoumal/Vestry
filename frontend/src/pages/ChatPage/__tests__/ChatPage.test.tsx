import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-router-dom', () => ({
  useLocation: () => ({ pathname: '/chat', search: '' }),
  useNavigate: () => vi.fn(),
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  streamAgentChat: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
  streamAgentChat: apiMocks.streamAgentChat,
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
  }: {
    input: string
    setInput: (value: string) => void
    handleSend: () => void
    isProcessing: boolean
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
    </div>
  ),
}))

vi.mock('../ChatSessionSidebar', () => ({
  ChatSessionSidebar: ({
    currentSessionId,
    onSessionSelect,
    onNewSession,
  }: {
    currentSessionId: string
    onSessionSelect: (sessionId: string) => void
    onNewSession: () => void
  }) => (
    <div>
      <button type="button" onClick={() => onSessionSelect('session-b')}>
        switch-session
      </button>
      <button type="button" onClick={onNewSession}>
        new-session
      </button>
      <span data-testid="current-session">{currentSessionId}</span>
    </div>
  ),
}))

vi.mock('../TranscriptRow', () => ({
  TranscriptRow: ({
    msg,
  }: {
    msg: {
      id: number
      content: string
    }
  }) => <div data-testid={`message-${msg.id}`}>{msg.content}</div>,
}))

vi.mock('../ThinkingBlock', () => ({
  ThinkingBlock: ({
    steps,
    isComplete,
    reasoningText,
  }: {
    steps: Array<unknown>
    isComplete: boolean
    reasoningText?: string
  }) => (
    <div data-testid="thinking-block">
      {steps.length}:{String(isComplete)}|{reasoningText ?? ''}
    </div>
  ),
}))

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => <div data-testid="gradual-blur" />,
}))

vi.mock('@/components/widgets', () => ({
  StructuredDocumentRenderer: ({
    parts,
    facts,
    onFactSelect,
  }: {
    parts: Array<Record<string, unknown>>
    facts: Array<{ id: string; display_value: string }>
    onFactSelect?: (factId: string) => void
  }) => (
    <div data-testid="structured-document-renderer">
      <div data-testid="structured-document-parts">{JSON.stringify(parts)}</div>
      <div data-testid="structured-document-facts">
        {facts.map((fact) => fact.display_value).join(',')}
      </div>
      <button
        type="button"
        aria-label="select-first-fact"
        onClick={() => {
          if (facts[0]) {
            onFactSelect?.(facts[0].id)
          }
        }}
      >
        select fact
      </button>
    </div>
  ),
  ReferenceList: ({
    facts = [],
    selectedFactId,
    scopeId,
  }: {
    facts?: Array<{ id: string }>
    selectedFactId?: string | null
    scopeId?: string
  }) => (
    <div data-testid="evidence-panel">
      scope:{scopeId ?? 'none'}|{selectedFactId ?? 'none'}|{facts.map((fact) => fact.id).join(',')}
    </div>
  ),
  Markdown: ({
    content,
    scopeId,
  }: {
    content: string
    scopeId?: string
  }) => (
    <div data-testid="markdown-fallback">
      scope:{scopeId ?? 'none'}|{content}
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
  }
})

import ChatPage from '../ChatPage'

type StreamCall = {
  endpoint?: string
  body?: Record<string, unknown>
  signal?: AbortSignal
  onRunStarted?: (payload: Record<string, unknown>) => void
  onPhase?: (payload: Record<string, unknown>) => void
  onRetrieval?: (payload: Record<string, unknown>) => void
  onToolCall?: (payload: Record<string, unknown>) => void
  onToolPermissionRequest?: (payload: Record<string, unknown>) => void
  onToolPermissionResolved?: (payload: Record<string, unknown>) => void
  onToolResult?: (payload: Record<string, unknown>) => void
  onAnswerDelta?: (payload: Record<string, unknown>) => void
  onVerification?: (payload: Record<string, unknown>) => void
  onArtifact?: (payload: Record<string, unknown>) => void
  onRunCompleted?: (payload: Record<string, unknown>) => void
  onRunFailed?: (payload: Record<string, unknown>) => void
  onResult?: (chunk: Record<string, unknown>) => void
  resolve?: () => void
}

const streamCalls: StreamCall[] = []
let storage: Record<string, string> = {}
let queryClient: QueryClient

const renderChatPage = () =>
  render(
    <QueryClientProvider client={queryClient}>
      <ChatPage />
    </QueryClientProvider>
  )

const buildFact = (
  overrides: Partial<{
    id: string
    source: 'quant' | 'calc' | 'scout'
    kind: 'metric' | 'price' | 'ratio' | 'cashflow' | 'simulation' | 'derived'
    label: string
    display_value: string
    query_timestamp: string
    fact_scope: 'user_financial' | 'external_market' | 'derived'
    url: string
  }> = {}
) => ({
  id: 'fact_0001',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-23T00:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

const buildProvenance = (
  title: string,
  overrides: Partial<{
    provenance_id: string
    source_kind: string
    locator: { uri?: string | null }
  }> = {}
) => ({
  provenance_id: 'prov_123',
  source_kind: 'web',
  title,
  locator: { uri: 'https://example.com/runway-report' },
  metadata: {},
  ...overrides,
})

const buildEvidence = (
  overrides: Partial<{
    record_id: string
    kind: string
    label: string
    summary: string
    value: Record<string, unknown>
    provenance_ids: string[]
    metadata: Record<string, unknown>
  }> = {}
) => ({
  record_id: 'evidence_123',
  kind: 'metric',
  label: 'Runway',
  summary: 'Runway remains healthy.',
  value: { months: 7.5 },
  provenance_ids: ['prov_123'],
  metadata: { unit: 'months' },
  ...overrides,
})

const buildRunCompleted = (
  text: string,
  overrides: Partial<{
    run_id: string
    sequence: number
    node: string | null
    output: Record<string, unknown>
  }> = {}
) => ({
  event: 'run_completed',
  run_id: 'run_123',
  sequence: 7,
  node: null,
  output: {
    answer: {
      format: 'markdown',
      text,
    },
    evidence: {
      records: [buildEvidence()],
      provenance: [buildProvenance('Runway report')],
    },
    artifacts: [],
    usage: {
      input_tokens: 10,
      output_tokens: 20,
      reasoning_tokens: 30,
    },
    duration_ms: 1200,
  },
  ...overrides,
})

const sendMessage = (message: string) => {
  fireEvent.change(screen.getByLabelText('chat-input'), {
    target: { value: message },
  })
  fireEvent.click(screen.getByRole('button', { name: 'send' }))
}

describe('ChatPage stream cancellation', () => {
  beforeEach(() => {
    streamCalls.length = 0
    storage = {}
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => (Object.hasOwn(storage, key) ? storage[key] : null),
      setItem: (key: string, value: string) => {
        storage[key] = value
      },
      removeItem: (key: string) => {
        delete storage[key]
      },
      clear: () => {
        for (const key of Object.keys(storage)) {
          delete storage[key]
        }
      },
      key: () => null,
      get length() {
        return Object.keys(storage).length
      },
    } as Storage)

    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'error').mockImplementation(() => {})

    apiMocks.customFetch.mockReset()
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/provider') {
        return Promise.resolve({ provider: 'xai', model: 'test-model' })
      }

      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/approve') {
        return Promise.resolve({
          proposal: {
            proposal_id: 'prop_123',
            status: 'approved',
            execution_result: { transaction_id: 'tx_123', success: true },
          },
        })
      }

      if (url.startsWith('/agents/sessions/') && url.endsWith('/history')) {
        return Promise.resolve([])
      }

      return Promise.resolve([])
    })

    apiMocks.streamAgentChat.mockReset()
    apiMocks.streamAgentChat.mockImplementation((options: StreamCall) => {
      streamCalls.push(options)

      return new Promise<void>((resolve, reject) => {
        if (!options.signal) {
          reject(new Error('Missing abort signal'))
          return
        }

        if (options.signal.aborted) {
          reject(new DOMException('Aborted', 'AbortError'))
          return
        }

        const handleAbort = () => {
          options.signal?.removeEventListener('abort', handleAbort)
          reject(new DOMException('Aborted', 'AbortError'))
        }

        options.resolve = () => {
          options.signal?.removeEventListener('abort', handleAbort)
          resolve()
        }

        options.signal.addEventListener('abort', handleAbort, { once: true })
      })
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('aborts the previous stream before starting a new request', async () => {
    renderChatPage()

    expect(screen.getByText(/Alex Chen/)).toBeInTheDocument()
    expect(screen.queryByText(/Jiajun/)).not.toBeInTheDocument()

    sendMessage('first question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    const firstSignal = streamCalls[0].signal

    sendMessage('second question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2)
      expect(firstSignal?.aborted).toBe(true)
    })
  })

  it('aborts the active stream on session switch and ignores stale callbacks', async () => {
    renderChatPage()

    sendMessage('first question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    const firstCall = streamCalls[0]

    fireEvent.click(screen.getByRole('button', { name: 'switch-session' }))

    await waitFor(() => {
      expect(firstCall.signal?.aborted).toBe(true)
    })

    sendMessage('second question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2)
    })

    act(() => {
      firstCall.onRunCompleted?.(buildRunCompleted('stale result'))
    })

    expect(screen.queryByText('stale result')).not.toBeInTheDocument()
    expect(screen.queryByText(/Error:/)).not.toBeInTheDocument()
  })

  it('replays session history from canonical parts without legacy document fallbacks', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/provider') {
        return Promise.resolve({ provider: 'xai', model: 'test-model' })
      }

      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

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
            parts: [
              { type: 'text', text: '## Canonical heading\n\n- Canonical answer ' },
              { type: 'ref', fact_id: 'fact_0001' },
            ],
            facts: [buildFact()],
            formula_fact_ids: {},
            document: {
              blocks: [
                {
                  id: 'block_0001',
                  type: 'heading',
                  parts: [{ kind: 'text', text: 'Legacy heading' }],
                },
                {
                  id: 'block_0002',
                  type: 'bullet_item',
                  parts: [
                    { kind: 'text', text: 'Legacy answer ' },
                    { kind: 'fact_ref', fact_id: 'fact_0001' },
                  ],
                },
              ],
            },
          },
        ])
      }

      if (url.startsWith('/agents/sessions/') && url.endsWith('/history')) {
        return Promise.resolve([])
      }

      return Promise.resolve([])
    })

    renderChatPage()

    fireEvent.click(screen.getByRole('button', { name: 'switch-session' }))

    await waitFor(() => {
      expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    })

    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent(
      '## Canonical heading'
    )
    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent('- Canonical answer')
    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent('fact_0001')
  })

  it('keeps restored history rows stable when sending immediately after restore', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(1_000_000)

    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/provider') {
        return Promise.resolve({ provider: 'xai', model: 'test-model' })
      }

      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/session-b/history') {
        return Promise.resolve([
          {
            id: 'hist-restore',
            query: 'restored question',
            created_at: '2026-03-24T00:00:00Z',
            response_summary: 'Restored answer',
            source_urls: [],
            references: [],
            formulas: {},
            parts: [
              { type: 'text', text: 'Restored answer ' },
              { type: 'ref', fact_id: 'fact_0001' },
            ],
            facts: [buildFact()],
            formula_fact_ids: {},
          },
        ])
      }

      if (url.startsWith('/agents/sessions/') && url.endsWith('/history')) {
        return Promise.resolve([])
      }

      return Promise.resolve([])
    })

    renderChatPage()

    fireEvent.click(screen.getByRole('button', { name: 'switch-session' }))

    await waitFor(() => {
      expect(screen.getByText('restored question')).toBeInTheDocument()
      expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    })

    sendMessage('live question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
      expect(screen.getByText('live question')).toBeInTheDocument()
    })

    const liveCall = streamCalls[0]

    act(() => {
      liveCall.onRunCompleted?.(buildRunCompleted('Live answer'))
    })

    await act(async () => {
      liveCall.resolve?.()
    })

    const renderedParts = screen.getAllByTestId('structured-document-parts')

    expect(renderedParts).toHaveLength(2)
    expect(renderedParts[0]).toHaveTextContent('Restored answer')
    expect(renderedParts[0]).not.toHaveTextContent('Live answer')
    expect(renderedParts[1]).toHaveTextContent('Live answer')
  })

  it('aborts the active stream when the component unmounts', async () => {
    const { unmount } = renderChatPage()

    sendMessage('first question')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    const firstSignal = streamCalls[0].signal

    unmount()

    await waitFor(() => {
      expect(firstSignal?.aborted).toBe(true)
    })
  })

  it('consumes the SSE analysis path and stores flat analysis parts', async () => {
    renderChatPage()

    sendMessage('show me my runway')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    const firstCall = streamCalls[0]

    expect(firstCall.endpoint).toBe('/agents/analyze/sse')
    expect(firstCall.body).toMatchObject({
      query: 'show me my runway',
      provider: 'xai',
      provider_model: 'grok-4.3-latest',
    })
    expect(firstCall.body).not.toHaveProperty('model')

    act(() => {
      firstCall.onRunStarted?.({
        event: 'run_started',
        run_id: 'run_123',
        sequence: 0,
        node: 'bootstrap',
        graph: 'vestry_langgraph',
        input: 'show me my runway',
        thread_id: 'session-a',
        assistant_id: null,
        metadata: { surface: 'chat' },
      })
      firstCall.onToolCall?.({
        event: 'tool_call',
        run_id: 'run_123',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call_1',
        tool_name: 'quant_deep_scan',
        arguments: { window_months: 3 },
      })
      firstCall.onToolResult?.({
        event: 'tool_result',
        run_id: 'run_123',
        sequence: 2,
        node: 'tool_execution',
        call_id: 'call_1',
        tool_name: 'quant_deep_scan',
        summary: 'Quant refreshed net-burn runway facts',
        status: 'success',
        duration_ms: 42,
        output: { net_burn_runway_months: 7.5 },
        provenance: [buildProvenance('Net-burn runway report')],
        evidence: [buildEvidence()],
        artifacts: [],
      })
      firstCall.onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run_123',
        sequence: 3,
        node: 'synthesis',
        format: 'markdown',
        delta: 'draft narrative ',
      })
      firstCall.onRunCompleted?.(buildRunCompleted('committed narrative'))
    })

    await waitFor(() => {
      expect(screen.getByTestId('thinking-block')).toHaveTextContent(
        '4:true|Used 30 reasoning tokens.'
      )
      expect(screen.getByTestId('structured-document-parts')).toHaveTextContent(
        'committed narrative'
      )
    })

    await act(async () => {
      firstCall.resolve?.()
    })

    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent('committed narrative')
    expect(screen.getByTestId('structured-document-parts')).not.toHaveTextContent('draft narrative')
    expect(screen.getByTestId('structured-document-facts')).toHaveTextContent('7.5 months')
    expect(screen.getByTestId('evidence-panel')).toHaveTextContent(
      'scope:message-2|none|evidence_123'
    )
    expect(screen.queryByText('Verify numbers')).not.toBeInTheDocument()
    expect(screen.queryByTestId('markdown-fallback')).not.toBeInTheDocument()
    expect(screen.getByText('1 source')).toBeInTheDocument()
    expect(screen.queryByTestId('formula-accordion')).not.toBeInTheDocument()
    expect(screen.queryByText('Record runway adjustment')).not.toBeInTheDocument()

    expect(apiMocks.customFetch.mock.calls.some((call) => call[0] === '/agents/approve')).toBe(
      false
    )
  })

  it('renders ask-user-question cards one width tier wider while keeping them centered', async () => {
    renderChatPage()

    sendMessage('categorize this transaction')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    act(() => {
      streamCalls[0].onToolPermissionRequest?.({
        event: 'tool_permission_request',
        run_id: 'run_ask_1',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-clarify-1',
        tool_name: 'ask_user_question',
        arguments: {
          questions: [
            {
              header: 'Account',
              question: 'Which account?',
              multiSelect: false,
              options: [
                { label: 'Checking', description: 'Main' },
                { label: 'Credit', description: 'Card' },
              ],
            },
          ],
        },
        reason: 'User must choose.',
        matched_rule: 'requires-user-interaction',
      })
    })

    const questionCard = await screen.findByRole('region', { name: 'Questions' })
    const wrapper = questionCard.parentElement

    expect(wrapper).not.toBeNull()
    expect(wrapper?.className).toContain('mx-auto')
    expect(wrapper?.className).toContain('max-w-[min(36rem,88%)]')
  })
})
