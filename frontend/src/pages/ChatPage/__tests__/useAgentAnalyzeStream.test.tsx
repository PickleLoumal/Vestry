import { act, renderHook, waitFor } from '@testing-library/react'
import { useCallback, useRef, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type ChatPageAction, chatPageReducer } from '../chatPageReducer'
import type { ChatMention } from '../mentions/types'
import type { ChatMessage } from '../types'
import { useAgentAnalyzeStream } from '../useAgentAnalyzeStream'

const apiMocks = vi.hoisted(() => ({
  streamAgentChat: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  streamAgentChat: apiMocks.streamAgentChat,
}))

vi.mock('../chatModelSelection', () => ({
  getModelById: (modelId: string) => ({
    provider: modelId.startsWith('gemini') ? 'gemini' : 'xai',
    providerModel: modelId.startsWith('gemini')
      ? 'gemini-3-flash-preview'
      : modelId === 'fast'
        ? 'grok-4.3-latest'
        : 'grok-4.3-latest',
  }),
}))

vi.mock('../utils', () => ({
  getTimeCode: () => '10:00:00',
}))

type ProvenanceRecordLike = {
  provenance_id: string
  source_kind:
    | 'ledger'
    | 'tool'
    | 'memory'
    | 'document'
    | 'web'
    | 'market'
    | 'user'
    | 'system'
    | 'derived'
  title: string
  snippet?: string | null
  locator?: {
    uri: string | null
    path?: string | null
    record_key?: string | null
    start_char?: number | null
    end_char?: number | null
  } | null
  metadata?: Record<string, unknown>
}

type EvidenceRecordLike = {
  record_id: string
  kind: 'fact' | 'metric' | 'finding' | 'verification' | 'calculation' | 'quote'
  label: string
  summary: string
  value?: unknown
  confidence?: number | null
  provenance_ids?: string[]
  metadata?: Record<string, unknown>
}

type RunCompletedLike = {
  event: 'run_completed'
  run_id: string
  sequence: number
  node: string | null
  output: {
    answer: {
      format: 'markdown' | 'text'
      text: string
      visibility?: 'user' | 'transient'
    }
    evidence?: {
      records?: EvidenceRecordLike[]
      provenance?: ProvenanceRecordLike[]
    }
    artifacts?: Array<Record<string, unknown>>
    usage?: { input_tokens: number; output_tokens: number; reasoning_tokens: number } | null
    duration_ms?: number | null
  }
}

type StreamCall = {
  endpoint?: string
  body?: Record<string, unknown>
  signal?: AbortSignal
  throwOnValidationError?: boolean
  onReasoningDelta?: (payload: {
    event: 'reasoning_delta'
    run_id: string
    sequence: number
    node: string | null
    delta: string
  }) => void
  onReasoning?: (payload: {
    event: 'reasoning'
    run_id: string
    sequence: number
    node: string | null
    reasoning_tokens: number
  }) => void
  onRunStarted?: (payload: {
    event: 'run_started'
    run_id: string
    sequence: number
    node: string | null
    graph: string
    input: string
    thread_id: string | null
    assistant_id?: string | null
    metadata?: Record<string, unknown>
  }) => void
  onPhase?: (payload: {
    event: 'phase'
    run_id: string
    sequence: number
    node: string | null
    phase: string
    status: 'started' | 'completed' | 'failed'
    message: string | null
    metadata?: Record<string, unknown>
  }) => void
  onRetrieval?: (payload: {
    event: 'retrieval'
    run_id: string
    sequence: number
    node: string | null
    source: string
    query: string
    items?: Array<{ provenance: ProvenanceRecordLike; score: number | null }>
    duration_ms: number | null
  }) => void
  onToolCall?: (payload: {
    event: 'tool_call'
    run_id: string
    sequence: number
    node: string | null
    call_id: string
    tool_name: string
    arguments?: Record<string, unknown>
  }) => void
  onToolPermissionRequest?: (payload: {
    event: 'tool_permission_request'
    run_id: string
    sequence: number
    node: string | null
    call_id: string
    tool_name: string
    arguments?: Record<string, unknown>
    reason?: string | null
    matched_rule?: string | null
  }) => void
  onToolPermissionResolved?: (payload: {
    event: 'tool_permission_resolved'
    run_id: string
    sequence: number
    node: string | null
    call_id: string
    tool_name: string
    decision: 'allow' | 'ask' | 'deny' | 'passthrough'
    reason?: string | null
    matched_rule?: string | null
  }) => void
  onToolResult?: (payload: {
    event: 'tool_result'
    run_id: string
    sequence: number
    node: string | null
    call_id: string
    tool_name: string
    status: 'success' | 'error'
    summary: string
    output?: unknown
    provenance?: ProvenanceRecordLike[]
    evidence?: EvidenceRecordLike[]
    artifacts?: Array<Record<string, unknown>>
    duration_ms: number | null
  }) => void
  onAnswerDelta?: (payload: {
    event: 'answer_delta'
    run_id: string
    sequence: number
    node: string | null
    format: 'markdown' | 'text'
    delta: string
    visibility?: 'user' | 'transient'
  }) => void
  onVerification?: (payload: {
    event: 'verification'
    run_id: string
    sequence: number
    node: string | null
    verifier: string
    status: 'passed' | 'flagged' | 'failed'
    summary: string
    provenance?: ProvenanceRecordLike[]
    issues?: Array<{
      severity: 'info' | 'warning' | 'error'
      message: string
      evidence_id: string | null
    }>
    evidence?: EvidenceRecordLike[]
  }) => void
  onArtifact?: (payload: {
    event: 'artifact'
    run_id: string
    sequence: number
    node: string | null
    provenance?: ProvenanceRecordLike[]
    artifact: Record<string, unknown>
  }) => void
  onRunCompleted?: (payload: RunCompletedLike) => void
  onRunFailed?: (payload: {
    event: 'run_failed'
    run_id: string
    sequence: number
    node: string | null
    error: {
      code: string | null
      message: string
      retryable: boolean
      details?: Record<string, unknown>
    }
  }) => void
  resolve?: () => void
}

const streamCalls: StreamCall[] = []

const buildSource = (
  overrides: Partial<{
    url: string
    title?: string | null
    source_type: string
  }> = {}
) => ({
  url: 'https://example.com/runway-report',
  title: 'Runway report',
  source_type: 'web',
  ...overrides,
})

const buildProvenance = (
  text: string,
  overrides: Partial<{
    provenance_id: string
    source_kind: ProvenanceRecordLike['source_kind']
    title: string
    locator: ProvenanceRecordLike['locator']
  }> = {}
) => ({
  provenance_id: 'prov-1',
  source_kind: 'web' as const,
  title: text,
  snippet: 'Cash balance divided by burn rate.',
  locator: {
    uri: 'https://example.com/runway-report',
    path: 'body',
    record_key: 'runway',
    start_char: 0,
    end_char: 24,
  },
  metadata: {},
  ...overrides,
})

const buildEvidence = (overrides: Partial<EvidenceRecordLike> = {}): EvidenceRecordLike => ({
  record_id: 'evidence-1',
  kind: 'metric',
  label: 'Runway',
  summary: 'Runway remains healthy.',
  value: { months: 7.5 },
  confidence: 1,
  provenance_ids: ['prov-1'],
  metadata: { unit: 'months' },
  ...overrides,
})

const buildRunCompleted = (
  text: string,
  overrides: Partial<RunCompletedLike> = {}
): RunCompletedLike => ({
  event: 'run_completed',
  run_id: 'run-1',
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

const useHarness = ({
  webSearchEnabled = false,
  initialHistory = [],
}: {
  webSearchEnabled?: boolean
  initialHistory?: ChatMessage[]
} = {}) => {
  const [input, setInput] = useState('')
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>(initialHistory)
  const actionsRef = useRef<ChatPageAction[]>([])
  const nextMessageIdRef = useRef(1)
  const [refreshCount, setRefreshCount] = useState(0)
  const [requestStartedCount, setRequestStartedCount] = useState(0)

  const dispatchChatHistory = useCallback((action: ChatPageAction) => {
    actionsRef.current.push(action)
    setChatHistory((previous) => chatPageReducer(previous, action))
  }, [])

  const stream = useAgentAnalyzeStream({
    input,
    setInput,
    mentions,
    setMentions,
    sessionId: 'session-1',
    modelPreference: 'reasoning',
    webSearchEnabled,
    chatHistory,
    getNextMessageId: () => nextMessageIdRef.current++,
    dispatchChatHistory,
    onRequestStarted: () => {
      setRequestStartedCount((count) => count + 1)
    },
    onCurrentRequestSettled: () => {
      setRefreshCount((count) => count + 1)
    },
  })

  return {
    ...stream,
    input,
    setInput,
    chatHistory,
    actions: actionsRef.current,
    refreshCount,
    requestStartedCount,
  }
}

const startRequest = async (
  result: {
    current: {
      setInput: (value: string) => void
      handleSend: () => Promise<void>
    }
  },
  value: string
) => {
  act(() => {
    result.current.setInput(value)
  })

  act(() => {
    void result.current.handleSend()
  })

  await waitFor(() => {
    expect(streamCalls.length).toBeGreaterThan(0)
  })
}

const branchedHistory = (): ChatMessage[] => [
  {
    id: 1,
    role: 'user',
    content: 'original question',
    timestamp: '10:00:00',
    interactionId: 'turn-1',
  },
  {
    id: 2,
    role: 'strategist',
    content: 'original answer',
    timestamp: '10:00:01',
    interactionId: 'turn-1',
    parts: [{ type: 'text', text: 'original answer' }],
    facts: [],
    sources: [],
    proposalGroups: [],
    toolPermissions: [],
    usage: null,
    durationMs: null,
    verifiedClaims: [],
    formulaFactIds: {},
    selectedFactId: null,
  },
  {
    id: 3,
    role: 'user',
    content: 'follow up',
    timestamp: '10:00:02',
    interactionId: 'turn-2',
  },
  {
    id: 4,
    role: 'strategist',
    content: 'follow-up answer',
    timestamp: '10:00:03',
    interactionId: 'turn-2',
    parts: [{ type: 'text', text: 'follow-up answer' }],
    facts: [],
    sources: [],
    proposalGroups: [],
    toolPermissions: [],
    usage: null,
    durationMs: null,
    verifiedClaims: [],
    formulaFactIds: {},
    selectedFactId: null,
  },
]

describe('useAgentAnalyzeStream', () => {
  beforeEach(() => {
    streamCalls.length = 0
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'live_waiter_notified',
          session_id: 'session-1',
          call_id: 'call-live',
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      )
    )
    vi.spyOn(Date, 'now').mockImplementation(
      (() => {
        let now = 1_000_000
        return () => ++now
      })()
    )
    vi.spyOn(globalThis.crypto, 'randomUUID').mockImplementation(
      (() => {
        let count = 0
        return () =>
          `00000000-0000-4000-8000-${String(++count).padStart(12, '0')}` as ReturnType<
            Crypto['randomUUID']
          >
      })()
    )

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
    vi.restoreAllMocks()
  })

  it('ignores whitespace-only sends without mutating chat state', async () => {
    const { result } = renderHook(() => useHarness())

    act(() => {
      result.current.setInput('   \n\t  ')
    })

    await act(async () => {
      await result.current.handleSend()
    })

    expect(apiMocks.streamAgentChat).not.toHaveBeenCalled()
    expect(streamCalls).toHaveLength(0)
    expect(result.current.chatHistory).toEqual([])
    expect(result.current.input).toBe('   \n\t  ')
    expect(result.current.isProcessing).toBe(false)
    expect(result.current.requestStartedCount).toBe(0)
    expect(result.current.refreshCount).toBe(0)
  })

  it('dispatches stream callbacks through reducer actions and commits the canonical done payload', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'show me my runway')

    expect(result.current.requestStartedCount).toBe(1)
    expect(result.current.input).toBe('')
    expect(result.current.isProcessing).toBe(true)
    expect(streamCalls).toHaveLength(1)
    expect(streamCalls[0].endpoint).toBe('/agents/analyze/sse')
    expect(streamCalls[0].body).toMatchObject({
      query: 'show me my runway',
      session_id: 'session-1',
      provider: 'xai',
      provider_model: 'grok-4.3-latest',
      enable_web_search: false,
    })
    expect(streamCalls[0].body).not.toHaveProperty('model')
    expect(streamCalls[0].throwOnValidationError).toBe(true)

    const loadingMessageId = result.current.chatHistory[1]?.id
    expect(loadingMessageId).toBeDefined()

    act(() => {
      streamCalls[0].onRunStarted?.({
        event: 'run_started',
        run_id: 'run-1',
        sequence: 0,
        node: 'bootstrap',
        graph: 'vestry_langgraph',
        input: 'show me my runway',
        thread_id: 'session-1',
        assistant_id: null,
        metadata: { surface: 'chat' },
      })
      streamCalls[0].onPhase?.({
        event: 'phase',
        run_id: 'run-1',
        sequence: 1,
        node: 'planning',
        phase: 'planning',
        status: 'completed',
        message: 'Prepared retrieval-first execution plan.',
        metadata: { strategy: 'retrieval_first' },
      })
      streamCalls[0].onRetrieval?.({
        event: 'retrieval',
        run_id: 'run-1',
        sequence: 2,
        node: 'retrieval',
        source: 'web',
        query: 'runway context',
        items: [{ provenance: buildProvenance('Runway report'), score: 0.82 }],
        duration_ms: 14,
      })
      streamCalls[0].onToolCall?.({
        event: 'tool_call',
        run_id: 'run-1',
        sequence: 3,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'context_preflight',
        arguments: { selected_context_items: 1 },
      })
      streamCalls[0].onToolPermissionRequest?.({
        event: 'tool_permission_request',
        run_id: 'run-1',
        sequence: 4,
        node: 'tool_execution',
        call_id: 'call-2',
        tool_name: 'delete_transaction',
        arguments: { amount: 88.2 },
        reason: 'Approval required.',
        matched_rule: 'requires-user-interaction',
      })
      streamCalls[0].onToolPermissionResolved?.({
        event: 'tool_permission_resolved',
        run_id: 'run-1',
        sequence: 5,
        node: 'tool_execution',
        call_id: 'call-2',
        tool_name: 'delete_transaction',
        decision: 'deny',
        reason: 'Policy denied the request.',
        matched_rule: 'deny-ledger-write',
      })
      streamCalls[0].onToolResult?.({
        event: 'tool_result',
        run_id: 'run-1',
        sequence: 6,
        node: 'tool_execution',
        call_id: 'call-1',
        tool_name: 'context_preflight',
        status: 'success',
        summary: 'Prepared retrieved context for synthesis.',
        output: { selected_context_items: 1 },
        provenance: [buildProvenance('Runway report')],
        evidence: [buildEvidence()],
        artifacts: [],
        duration_ms: 42,
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 7,
        node: 'synthesis',
        format: 'markdown',
        delta: '## Runway\n\n',
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 8,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Healthy.',
      })
      streamCalls[0].onVerification?.({
        event: 'verification',
        run_id: 'run-1',
        sequence: 9,
        node: 'verification',
        verifier: 'guardian',
        status: 'flagged',
        summary: 'Deterministic post-answer verification is not yet implemented.',
        provenance: [buildProvenance('Runway report')],
        issues: [
          {
            severity: 'info',
            message: 'Verification remains advisory for now.',
            evidence_id: 'evidence-1',
          },
        ],
        evidence: [buildEvidence()],
      })
      streamCalls[0].onRunCompleted?.(buildRunCompleted('## Runway\n\nHealthy.'))
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
      expect(result.current.refreshCount).toBe(1)
    })

    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[0]).toMatchObject({
      role: 'user',
      interactionId: 'run-1',
    })
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'strategist',
      isLoading: false,
      sseComplete: true,
      interactionId: 'run-1',
      content: '## Runway\n\nHealthy.',
      toolPermissions: [
        {
          callId: 'call-2',
          toolName: 'delete_transaction',
          decision: 'deny',
          status: 'denied',
          reason: 'Policy denied the request.',
          matchedRule: 'deny-ledger-write',
        },
      ],
      sources: [buildSource()],
      formulas: {},
      parts: [{ type: 'text', text: '## Runway\n\nHealthy.' }],
      facts: [
        expect.objectContaining({
          id: 'evidence-1',
          source: 'scout',
          kind: 'metric',
          label: 'Runway',
          display_value: '7.5 months',
          fact_scope: 'external_market',
          tool_name: 'context_preflight',
          url: 'https://example.com/runway-report',
        }),
      ],
    })
    expect(result.current.chatHistory[1]).not.toHaveProperty('approvals')
    expect(result.current.chatHistory[1]?.thinkingSteps).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ type: 'log', action: 'Starting analysis pipeline' }),
        expect.objectContaining({ type: 'log', action: 'Calling context_preflight' }),
        expect.objectContaining({
          type: 'log',
          action: 'Permission required for delete_transaction',
        }),
        expect.objectContaining({
          type: 'log',
          action: 'Permission denied for delete_transaction',
        }),
        expect.objectContaining({ type: 'log', action: 'Completed context_preflight' }),
        expect.objectContaining({ type: 'log', action: 'Response ready' }),
      ])
    )

    const thinkingIndex = result.current.actions.findIndex(
      (action) => action.type === 'append_thinking_chunks'
    )
    const commitIndex = result.current.actions.findIndex(
      (action) => action.type === 'commit_assistant_done'
    )
    const markCompleteIndex = result.current.actions.findIndex(
      (action) => action.type === 'mark_sse_complete'
    )

    expect(thinkingIndex).toBeGreaterThanOrEqual(0)
    expect(commitIndex).toBeGreaterThan(thinkingIndex)
    expect(markCompleteIndex).toBeGreaterThan(commitIndex)
    expect(result.current.actions[commitIndex]).toMatchObject({
      type: 'commit_assistant_done',
      payload: { messageId: loadingMessageId },
    })
    expect(result.current.actions[markCompleteIndex]).toMatchObject({
      type: 'mark_sse_complete',
      messageId: loadingMessageId,
    })
  })

  it('includes manual web search opt-in in the analyze request body', async () => {
    const { result } = renderHook(() => useHarness({ webSearchEnabled: true }))

    await startRequest(result, 'find current hotel prices')

    expect(streamCalls[0].body).toMatchObject({
      query: 'find current hotel prices',
      enable_web_search: true,
    })
  })

  it('edits a prior user turn through the branch edit SSE endpoint', async () => {
    const initialHistory = branchedHistory()
    const firstMessage = initialHistory[0]!
    initialHistory[0] = {
      ...firstMessage,
      content: '@HSBC original question',
      mentions: [
        {
          type: 'account',
          id: 'acct-1',
          label_snapshot: 'HSBC',
        },
      ],
    }
    const { result } = renderHook(() => useHarness({ initialHistory }))

    act(() => {
      void result.current.handleEditMessage(1, 'edited question')
    })

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    expect(streamCalls[0].endpoint).toBe('/agents/sessions/session-1/interactions/turn-1/edit/sse')
    expect(streamCalls[0].body).toMatchObject({
      query: 'edited question',
      provider: 'xai',
      provider_model: 'grok-4.3-latest',
      enable_web_search: false,
      mentions: [],
      expected_active_tip_interaction_id: 'turn-2',
    })
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'edited question',
      '',
    ])
  })

  it('regenerates a prior assistant turn through the branch regenerate SSE endpoint', async () => {
    const { result } = renderHook(() => useHarness({ initialHistory: branchedHistory() }))

    act(() => {
      void result.current.handleRegenerate(2)
    })

    await waitFor(() => {
      expect(streamCalls).toHaveLength(1)
    })

    expect(streamCalls[0].endpoint).toBe(
      '/agents/sessions/session-1/interactions/turn-1/regenerate/sse'
    )
    expect(streamCalls[0].body).toMatchObject({
      provider: 'xai',
      provider_model: 'grok-4.3-latest',
      enable_web_search: false,
      expected_active_tip_interaction_id: 'turn-2',
    })
    expect(streamCalls[0].body).not.toHaveProperty('query')
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'original question',
      '',
    ])
  })

  it('submits tool-permission decisions through a continuation SSE stream', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'record that card spend')

    act(() => {
      streamCalls[0].onToolPermissionRequest?.({
        event: 'tool_permission_request',
        run_id: 'run-1',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-ask-1',
        tool_name: 'delete_transaction',
        arguments: { amount: 88.2 },
        reason: 'Approval required.',
        matched_rule: 'requires-user-interaction',
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 2,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Please review and approve the pending request before we continue.',
        visibility: 'transient',
      })
      streamCalls[0].onRunCompleted?.(
        buildRunCompleted('Please review and approve the pending request before we continue.', {
          sequence: 3,
          output: {
            answer: {
              format: 'markdown',
              text: 'Please review and approve the pending request before we continue.',
              visibility: 'transient',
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
        })
      )
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.chatHistory[1]?.toolPermissions?.[0]?.status).toBe('pending')
    })

    const permissionMessage = result.current.chatHistory[1]
    const permission = permissionMessage?.toolPermissions?.[0]
    expect(permissionMessage).toBeDefined()
    expect(permission).toBeDefined()
    vi.mocked(globalThis.fetch).mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: 'continuation_required',
          session_id: 'session-1',
          call_id: 'call-ask-1',
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      )
    )

    act(() => {
      void result.current.handleToolPermissionDecision(permissionMessage!.id, permission!, true)
    })

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2)
    })

    expect(streamCalls[1].endpoint).toBe('/agents/tool-permissions/resolve/sse')
    expect(streamCalls[1].body).toMatchObject({
      session_id: 'session-1',
      call_id: 'call-ask-1',
      approved: true,
    })
    expect(result.current.chatHistory[1]?.toolPermissions?.[0]?.status).toBe('allowed')
    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'strategist',
      isLoading: true,
      sseComplete: false,
    })

    act(() => {
      streamCalls[1].onToolPermissionResolved?.({
        event: 'tool_permission_resolved',
        run_id: 'run-2',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-ask-1',
        tool_name: 'delete_transaction',
        decision: 'allow',
        reason: 'User approved the action.',
        matched_rule: 'requires-user-interaction',
      })
      streamCalls[1].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-2',
        sequence: 2,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Transaction recorded.',
      })
      streamCalls[1].onRunCompleted?.(
        buildRunCompleted('Transaction recorded.', {
          run_id: 'run-2',
          sequence: 3,
        })
      )
    })

    await act(async () => {
      streamCalls[1].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.chatHistory[1]?.isLoading).toBe(false)
    })

    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'strategist',
      content: 'Transaction recorded.',
      toolPermissions: [
        {
          callId: 'call-ask-1',
          status: 'allowed',
          decision: 'allow',
        },
      ],
    })
  })

  it('submits ask_user_question answers through resolve SSE with answers payload', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'which account for this spend?')

    const questions = [
      {
        header: 'Account',
        question: 'Which account?',
        multiSelect: false,
        options: [
          { label: 'Checking', description: '' },
          { label: 'Credit', description: '' },
        ],
      },
    ]

    act(() => {
      streamCalls[0].onToolPermissionRequest?.({
        event: 'tool_permission_request',
        run_id: 'run-1',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-clarify-1',
        tool_name: 'ask_user_question',
        arguments: { questions },
        reason: 'User must choose.',
        matched_rule: 'requires-user-interaction',
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 2,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Pick an account to continue.',
      })
      streamCalls[0].onRunCompleted?.(
        buildRunCompleted('Pick an account to continue.', {
          sequence: 3,
        })
      )
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.chatHistory[1]?.toolPermissions?.[0]?.status).toBe('pending')
    })

    const permissionMessage = result.current.chatHistory[1]
    const permission = permissionMessage?.toolPermissions?.[0]
    expect(permission?.toolName).toBe('ask_user_question')

    const answers = { 'Which account?': 'Checking' }
    vi.mocked(globalThis.fetch).mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: 'continuation_required',
          session_id: 'session-1',
          call_id: 'call-clarify-1',
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      )
    )

    act(() => {
      void result.current.handleAskUserQuestionSubmit(permissionMessage!.id, permission!, answers)
    })

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2)
    })

    expect(streamCalls[1].endpoint).toBe('/agents/tool-permissions/resolve/sse')
    expect(streamCalls[1].body).toMatchObject({
      session_id: 'session-1',
      call_id: 'call-clarify-1',
      approved: true,
      answers,
    })
    expect(result.current.chatHistory[1]?.toolPermissions?.[0]?.status).toBe('allowed')
  })

  it('keeps the thinking timer active while waiting for ask_user_question input', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'which account for this spend?')

    act(() => {
      streamCalls[0].onToolPermissionRequest?.({
        event: 'tool_permission_request',
        run_id: 'run-1',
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
              options: [{ label: 'Checking', description: '' }],
            },
          ],
        },
        reason: 'User must choose.',
        matched_rule: 'requires-user-interaction',
      })
    })

    await waitFor(() => {
      expect(result.current.chatHistory[1]).toMatchObject({
        isLoading: true,
        sseComplete: false,
      })
      expect(result.current.isProcessing).toBe(true)
    })
  })

  it('aborts the active request, ignores stale callbacks, and still marks the stream complete', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'first question')

    expect(streamCalls).toHaveLength(1)
    const loadingMessageId = result.current.chatHistory[1]?.id

    act(() => {
      result.current.abortActiveStream()
    })

    await waitFor(() => {
      expect(streamCalls[0].signal?.aborted).toBe(true)
      expect(result.current.isProcessing).toBe(false)
    })

    act(() => {
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 4,
        node: 'synthesis',
        format: 'markdown',
        delta: 'stale text',
      })
      streamCalls[0].onRunCompleted?.(buildRunCompleted('stale result'))
    })

    await waitFor(() => {
      expect(
        result.current.actions.some(
          (action) => action.type === 'mark_sse_complete' && action.messageId === loadingMessageId
        )
      ).toBe(true)
    })

    expect(result.current.refreshCount).toBe(0)
    expect(result.current.actions.some((action) => action.type === 'remove_loading_message')).toBe(
      false
    )
    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      id: loadingMessageId,
      role: 'strategist',
      isLoading: false,
      sseComplete: true,
      content: '',
      parts: [],
    })
  })

  it('restores the submitted prompt when stopped before thinking starts', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'first question')

    await waitFor(() => {
      expect(result.current.input).toBe('')
      expect(result.current.chatHistory).toHaveLength(2)
    })

    act(() => {
      result.current.abortActiveStream({ restorePromptIfNoThinking: true })
    })

    await waitFor(() => {
      expect(streamCalls[0].signal?.aborted).toBe(true)
      expect(result.current.input).toBe('first question')
      expect(result.current.isProcessing).toBe(false)
    })

    expect(result.current.actions.some((action) => action.type === 'remove_loading_message')).toBe(
      true
    )
    expect(result.current.actions.some((action) => action.type === 'remove_message')).toBe(true)
    expect(result.current.chatHistory).toHaveLength(0)
  })

  it('does not restore the prompt when stopped after thinking starts', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'first question')

    act(() => {
      streamCalls[0].onRunStarted?.({
        event: 'run_started',
        run_id: 'run-1',
        sequence: 1,
        node: null,
        graph: 'strategist',
        input: 'first question',
        thread_id: 'session-1',
      })
    })

    act(() => {
      result.current.abortActiveStream({ restorePromptIfNoThinking: true })
    })

    await waitFor(() => {
      expect(streamCalls[0].signal?.aborted).toBe(true)
      expect(result.current.input).toBe('')
      expect(result.current.isProcessing).toBe(false)
    })

    expect(result.current.actions.some((action) => action.type === 'remove_loading_message')).toBe(
      false
    )
    expect(result.current.chatHistory).toHaveLength(2)
  })

  it('aborts the previous stream before a new send and prevents stale finally cleanup from clearing the current request', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'first question')

    const firstLoadingMessageId = result.current.chatHistory[1]?.id
    expect(firstLoadingMessageId).toBeDefined()

    act(() => {
      result.current.setInput('second question')
    })

    act(() => {
      void result.current.handleSend()
    })

    await waitFor(() => {
      expect(streamCalls).toHaveLength(2)
      expect(streamCalls[0].signal?.aborted).toBe(true)
    })

    await waitFor(() => {
      expect(
        result.current.actions.some(
          (action) =>
            action.type === 'remove_loading_message' && action.messageId === firstLoadingMessageId
        )
      ).toBe(true)
      expect(
        result.current.actions.some(
          (action) =>
            action.type === 'mark_sse_complete' && action.messageId === firstLoadingMessageId
        )
      ).toBe(true)
    })

    expect(result.current.isProcessing).toBe(true)
    expect(result.current.refreshCount).toBe(0)
    expect(result.current.chatHistory).toHaveLength(3)
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'first question',
      'second question',
      '',
    ])

    await act(async () => {
      streamCalls[1].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
      expect(result.current.refreshCount).toBe(1)
    })
  })

  it('turns stream errors into a system message and settles the current request', async () => {
    apiMocks.streamAgentChat.mockReset()
    apiMocks.streamAgentChat.mockImplementationOnce(async (options: StreamCall) => {
      streamCalls.push(options)
      options.onRunFailed?.({
        event: 'run_failed',
        run_id: 'run-1',
        sequence: 8,
        node: 'synthesis',
        error: {
          code: 'SYNTHESIS_FAILED',
          message: 'Boom',
          retryable: false,
        },
      })
    })

    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'error question')

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
      expect(result.current.refreshCount).toBe(1)
    })

    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'system',
      content: 'Error: Boom',
      isLoading: false,
      sseComplete: true,
      parts: [],
      facts: [],
      sources: [],
    })
    expect(result.current.chatHistory[1]).not.toHaveProperty('approvals')
    expect(result.current.actions.map((action) => action.type)).toEqual(
      expect.arrayContaining(['commit_assistant_error', 'mark_sse_complete'])
    )
  })

  it('fails closed when the stream resolves without a terminal runtime event', async () => {
    apiMocks.streamAgentChat.mockReset()
    apiMocks.streamAgentChat.mockImplementationOnce(async (options: StreamCall) => {
      streamCalls.push(options)
      options.onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 5,
        node: 'synthesis',
        format: 'markdown',
        delta: 'partial answer',
      })
    })

    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'missing terminal')

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
      expect(result.current.refreshCount).toBe(1)
    })

    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'system',
      content: 'Error: LangGraph stream ended without a terminal event',
      isLoading: false,
      sseComplete: true,
      parts: [],
      facts: [],
      sources: [],
    })
    expect(result.current.chatHistory[1]).not.toHaveProperty('approvals')
  })

  it('dispatches reasoning_delta events to thinkingSteps and accumulates reasoningText', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'explain my burn rate')

    act(() => {
      streamCalls[0].onReasoningDelta?.({
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 0,
        node: 'synthesis',
        delta: 'I need to check the ledger. ',
      })
      streamCalls[0].onReasoningDelta?.({
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: 'Burn rate looks elevated.',
      })
      streamCalls[0].onReasoning?.({
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 2,
        node: 'synthesis',
        reasoning_tokens: 64,
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 3,
        node: 'synthesis',
        format: 'markdown',
        delta: '## Burn Rate\n\nElevated.',
      })
      streamCalls[0].onRunCompleted?.(buildRunCompleted('## Burn Rate\n\nElevated.'))
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
    })

    const msg = result.current.chatHistory[1]
    expect(msg).toBeDefined()

    // reasoning_delta steps must appear in thinkingSteps
    expect(msg?.thinkingSteps).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          type: 'reasoning_delta',
          text: 'I need to check the ledger. ',
        }),
        expect.objectContaining({
          type: 'reasoning_delta',
          text: 'Burn rate looks elevated.',
        }),
      ])
    )

    // reasoningText must be the concatenation of all deltas
    expect(msg?.reasoningText).toBe('I need to check the ledger. Burn rate looks elevated.')
  })

  it('appends token-count summary to reasoningText when only a reasoning event arrives (no deltas)', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'quick question')

    act(() => {
      streamCalls[0].onReasoning?.({
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 0,
        node: 'synthesis',
        reasoning_tokens: 512,
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Short answer.',
      })
      streamCalls[0].onRunCompleted?.(buildRunCompleted('Short answer.'))
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
    })

    const msg = result.current.chatHistory[1]
    // When no deltas arrived, the token-count summary is appended
    expect(msg?.reasoningText).toMatch(/512/)
  })

  it('appends a token-count fallback for a later turn after earlier reasoning deltas already arrived', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'multi-turn reasoning')

    act(() => {
      streamCalls[0].onReasoningDelta?.({
        event: 'reasoning_delta',
        run_id: 'run-1',
        sequence: 0,
        node: 'synthesis',
        delta: 'First turn reasoning. ',
      })
      streamCalls[0].onToolResult?.({
        event: 'tool_result',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        call_id: 'call-1',
        tool_name: 'quant_get_balance',
        status: 'success',
        summary: 'Fetched balance snapshot',
        output: { summary: 'Fetched balance snapshot' },
        provenance: [],
        evidence: [],
        artifacts: [],
        duration_ms: 12,
      })
      streamCalls[0].onReasoning?.({
        event: 'reasoning',
        run_id: 'run-1',
        sequence: 2,
        node: 'synthesis',
        reasoning_tokens: 128,
      })
      streamCalls[0].onAnswerDelta?.({
        event: 'answer_delta',
        run_id: 'run-1',
        sequence: 3,
        node: 'synthesis',
        format: 'markdown',
        delta: 'Second turn answer.',
      })
      streamCalls[0].onRunCompleted?.(buildRunCompleted('Second turn answer.'))
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
    })

    const msg = result.current.chatHistory[1]
    expect(msg?.reasoningText).toContain('First turn reasoning.')
    expect(msg?.reasoningText).toContain('128')
  })

  it('keeps the union of streamed and terminal sources after completion', async () => {
    const { result } = renderHook(() => useHarness())

    await startRequest(result, 'source union')

    act(() => {
      streamCalls[0].onRetrieval?.({
        event: 'retrieval',
        run_id: 'run-1',
        sequence: 1,
        node: 'retrieval',
        source: 'web',
        query: 'retrieval context',
        items: [
          {
            provenance: buildProvenance('Retrieved source', {
              provenance_id: 'prov-a',
              locator: { uri: 'https://retrieved.example/report' },
            }),
            score: 0.91,
          },
        ],
        duration_ms: 11,
      })
      streamCalls[0].onRunCompleted?.(
        buildRunCompleted('## Runway\n\nHealthy.', {
          output: {
            answer: {
              format: 'markdown',
              text: '## Runway\n\nHealthy.',
            },
            evidence: {
              records: [
                buildEvidence({
                  provenance_ids: ['prov-b'],
                }),
              ],
              provenance: [
                buildProvenance('Final source', {
                  provenance_id: 'prov-b',
                  locator: { uri: 'https://final.example/report' },
                }),
              ],
            },
            artifacts: [],
            usage: {
              input_tokens: 10,
              output_tokens: 20,
              reasoning_tokens: 30,
            },
            duration_ms: 1200,
          },
        })
      )
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    expect(result.current.chatHistory[1]?.sources).toEqual(
      expect.arrayContaining([
        {
          url: 'https://retrieved.example/report',
          title: 'Retrieved source',
          source_type: 'web',
        },
        {
          url: 'https://final.example/report',
          title: 'Final source',
          source_type: 'web',
        },
      ])
    )
  })
})
