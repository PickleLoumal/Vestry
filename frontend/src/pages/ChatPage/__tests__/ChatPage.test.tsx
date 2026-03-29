import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  streamAgentChat: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
  streamAgentChat: apiMocks.streamAgentChat,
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
  getModelById: (modelId: string) => ({
    provider: modelId.startsWith('deepseek')
      ? 'deepseek'
      : modelId.startsWith('gemini')
        ? 'gemini'
        : 'xai',
  }),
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

vi.mock('../WealthSidebar', () => ({
  WealthSidebar: () => <div data-testid="wealth-sidebar" />,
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
      <div data-testid="structured-document-facts">{facts.map((fact) => fact.display_value).join(',')}</div>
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
  onThinking?: (payload: { reasoning_tokens: number; text?: string }) => void
  onToolStart?: (payload: { call_id: string; tool_name: string; is_native: boolean }) => void
  onToolEnd?: (payload: {
    call_id: string
    tool_name: string
    summary: string
    duration_ms: number
    evidence?: Array<Record<string, unknown>>
  }) => void
  onText?: (payload: { text: string }) => void
  onRef?: (payload: { fact_id: string }) => void
  onApproval?: (payload: {
    proposal_id: string
    action_type: string
    summary: string
    details: Record<string, unknown>
    impact?: Record<string, unknown>
  }) => void
  onSource?: (payload: { url: string; title?: string | null; source_type: string }) => void
  onDone?: (payload: Record<string, unknown>) => void
  onResult?: (chunk: Record<string, unknown>) => void
  resolve?: () => void
}

const streamCalls: StreamCall[] = []
let storage: Record<string, string> = {}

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

const buildParts = (text: string) => [{ type: 'text' as const, text }]

const buildDone = (
  text: string,
  overrides: Partial<{
    response_id: string
    parts: Array<Record<string, unknown>>
    facts: Array<ReturnType<typeof buildFact>>
    sources: Array<{ url: string; title?: string | null; source_type: string }>
    approvals: Array<{
      proposal_id: string
      action_type: string
      summary: string
      details: Record<string, unknown>
      impact?: Record<string, unknown>
    }>
    usage: { input_tokens: number; output_tokens: number; reasoning_tokens: number }
    duration_ms: number
    formulas: Record<string, string>
    formula_fact_ids: Record<string, string[]>
  }> = {}
) => ({
  response_id: 'resp_123',
  parts: buildParts(text),
  facts: [buildFact()],
  sources: [],
  approvals: [],
  usage: {
    input_tokens: 10,
    output_tokens: 20,
    reasoning_tokens: 30,
  },
  duration_ms: 1200,
  formulas: {},
  formula_fact_ids: {},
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
    vi.stubGlobal(
      'localStorage',
      {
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
      } as Storage,
    )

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
    render(<ChatPage />)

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
    render(<ChatPage />)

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
      firstCall.onDone?.(buildDone('stale result'))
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
                  parts: [
                    { kind: 'text', text: 'Legacy heading' },
                  ],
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

    render(<ChatPage />)

    fireEvent.click(screen.getByRole('button', { name: 'switch-session' }))

    await waitFor(() => {
      expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    })

    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent('## Canonical heading')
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

    render(<ChatPage />)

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
      liveCall.onDone?.(
        buildDone('Live answer', {
          parts: [
            { type: 'text', text: 'Live answer ' },
            { type: 'ref', fact_id: 'fact_0001' },
          ],
        })
      )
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
    const { unmount } = render(<ChatPage />)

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
    render(<ChatPage />)

    sendMessage('show me my runway')

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    const firstCall = streamCalls[0]

    expect(firstCall.endpoint).toBe('/agents/analyze/sse')
    expect(firstCall.body).toMatchObject({
      query: 'show me my runway',
      model: 'reasoning',
    })

    act(() => {
      firstCall.onThinking?.({
        reasoning_tokens: 12,
      })
      firstCall.onToolStart?.({
        call_id: 'call_1',
        tool_name: 'quant_deep_scan',
        is_native: false,
      })
      firstCall.onToolEnd?.({
        call_id: 'call_1',
        tool_name: 'quant_deep_scan',
        summary: 'Quant refreshed runway facts',
        duration_ms: 42,
        evidence: [buildFact({ url: 'https://example.com/runway-report' })],
      })
      firstCall.onText?.({
        text: 'draft narrative ',
      })
      firstCall.onApproval?.({
        proposal_id: 'prop_123',
        action_type: 'create_transaction',
        summary: 'Record runway adjustment',
        details: { currency: 'HKD' },
        impact: { cash_delta: -88.2 },
      })
      firstCall.onDone?.(
        buildDone('committed narrative', {
          parts: [
            { type: 'text', text: 'committed narrative ' },
            { type: 'ref', fact_id: 'fact_0001' },
          ],
          facts: [buildFact({ url: 'https://example.com/runway-report' })],
          formulas: {
            runway_math: '100-20',
          },
          sources: [
            {
              url: 'https://example.com/runway-report',
              title: 'Runway report',
              source_type: 'web',
            },
          ],
          approvals: [
            {
              proposal_id: 'prop_123',
              action_type: 'create_transaction',
              summary: 'Record runway adjustment',
              details: { currency: 'HKD' },
              impact: { cash_delta: -88.2 },
            },
          ],
        })
      )
    })

    await waitFor(() => {
      expect(screen.getByTestId('thinking-block')).toHaveTextContent('2:true|Used 30 reasoning tokens.')
      expect(screen.getByTestId('structured-document-renderer')).toHaveTextContent('USD 100')
    })

    await act(async () => {
      firstCall.resolve?.()
    })

    expect(screen.getByTestId('structured-document-parts')).toHaveTextContent('committed narrative')
    expect(screen.getByTestId('structured-document-parts')).not.toHaveTextContent('draft narrative')
    expect(screen.getByTestId('evidence-panel')).toHaveTextContent(/^scope:message-\d+\|none\|fact_0001$/)
    expect(screen.queryByText('Verify numbers')).not.toBeInTheDocument()
    expect(screen.queryByTestId('markdown-fallback')).not.toBeInTheDocument()
    expect(screen.getByTestId('formula-accordion')).toHaveTextContent('runway_math')
    expect(screen.getByText('1 source')).toBeInTheDocument()
    expect(screen.getByText('Record runway adjustment')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'select-first-fact' }))

    expect(screen.getByTestId('evidence-panel')).toHaveTextContent(/^scope:message-\d+\|fact_0001\|fact_0001$/)

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() => {
      expect(
        apiMocks.customFetch.mock.calls.some((call) => call[0] === '/agents/approve')
      ).toBe(true)
    })

    await waitFor(() => {
      expect(screen.getByText('Approved')).toBeInTheDocument()
    })

    expect(
      apiMocks.customFetch.mock.calls.some((call) => call[0] === '/agents/verify')
    ).toBe(false)
  })
})
