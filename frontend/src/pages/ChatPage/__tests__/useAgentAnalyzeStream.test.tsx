import { act, renderHook, waitFor } from '@testing-library/react'
import { useCallback, useRef, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { chatPageReducer, type ChatPageAction } from '../chatPageReducer'
import type { ChatMessage } from '../types'
import { useAgentAnalyzeStream } from '../useAgentAnalyzeStream'

const apiMocks = vi.hoisted(() => ({
  streamAgentChat: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  streamAgentChat: apiMocks.streamAgentChat,
}))

vi.mock('../ChatInput', () => ({
  getModelById: (modelId: string) => ({
    provider: modelId.startsWith('deepseek')
      ? 'deepseek'
      : modelId.startsWith('gemini')
        ? 'gemini'
        : 'xai',
  }),
}))

vi.mock('../utils', () => ({
  getTimeCode: () => '10:00:00',
}))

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
  onDone?: (payload: {
    response_id: string
    parts: Array<Record<string, unknown>>
    facts: Array<Record<string, unknown>>
    sources: Array<Record<string, unknown>>
    approvals: Array<Record<string, unknown>>
    usage: { input_tokens: number; output_tokens: number; reasoning_tokens: number }
    duration_ms: number
    formulas: Record<string, string>
    formula_fact_ids: Record<string, string[]>
  }) => void
  onError?: (chunk: { detail?: string }) => void
  resolve?: () => void
}

const streamCalls: StreamCall[] = []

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
  id: 'fact-1',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-28T10:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

const buildApproval = (
  overrides: Partial<{
    proposal_id: string
    action_type: string
    summary: string
    details: Record<string, unknown>
    impact?: Record<string, unknown>
  }> = {}
) => ({
  proposal_id: 'proposal-1',
  action_type: 'create_transaction',
  summary: 'Record runway adjustment',
  details: { amount: 42 },
  impact: { cash_delta: -42 },
  ...overrides,
})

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

const buildDone = (
  text: string,
  overrides: Partial<{
    response_id: string
    parts: Array<Record<string, unknown>>
    facts: Array<Record<string, unknown>>
    sources: Array<Record<string, unknown>>
    approvals: Array<Record<string, unknown>>
    usage: { input_tokens: number; output_tokens: number; reasoning_tokens: number }
    duration_ms: number
    formulas: Record<string, string>
    formula_fact_ids: Record<string, string[]>
  }> = {}
) => ({
  response_id: 'resp-1',
  parts: [{ type: 'text', text }, { type: 'ref', fact_id: 'fact-1' }],
  facts: [buildFact()],
  sources: [buildSource()],
  approvals: [buildApproval()],
  usage: {
    input_tokens: 10,
    output_tokens: 20,
    reasoning_tokens: 30,
  },
  duration_ms: 1200,
  formulas: { runway_math: '100-20' },
  formula_fact_ids: { runway_math: ['fact-1'] },
  ...overrides,
})

const useHarness = () => {
  const [input, setInput] = useState('')
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([])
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
    sessionId: 'session-1',
    modelPreference: 'reasoning',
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

const startRequest = async (result: {
  current: {
    setInput: (value: string) => void
    handleSend: () => Promise<void>
  }
}, value: string) => {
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

describe('useAgentAnalyzeStream', () => {
  beforeEach(() => {
    streamCalls.length = 0
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(Date, 'now').mockImplementation(
      (() => {
        let now = 1_000_000
        return () => ++now
      })()
    )
    vi.spyOn(globalThis.crypto, 'randomUUID').mockImplementation(
      (() => {
        let count = 0
        return () => `request-${++count}`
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
      model: 'reasoning',
    })

    const loadingMessageId = result.current.chatHistory[1]?.id
    expect(loadingMessageId).toBeDefined()

    act(() => {
      streamCalls[0].onThinking?.({ reasoning_tokens: 12, text: 'streamed reasoning ' })
      streamCalls[0].onToolStart?.({
        call_id: 'call-1',
        tool_name: 'quant_scan',
        is_native: false,
      })
      streamCalls[0].onToolEnd?.({
        call_id: 'call-1',
        tool_name: 'quant_scan',
        summary: 'Quant refreshed runway facts',
        duration_ms: 42,
        evidence: [buildFact()],
      })
      streamCalls[0].onSource?.(buildSource())
      streamCalls[0].onApproval?.(buildApproval())
      streamCalls[0].onText?.({ text: 'draft narrative ' })
      streamCalls[0].onRef?.({ fact_id: 'fact-1' })
      streamCalls[0].onDone?.(buildDone('committed narrative '))
    })

    await act(async () => {
      streamCalls[0].resolve?.()
    })

    await waitFor(() => {
      expect(result.current.isProcessing).toBe(false)
      expect(result.current.refreshCount).toBe(1)
    })

    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      role: 'strategist',
      isLoading: false,
      sseComplete: true,
      content: 'committed narrative USD 100',
      reasoningText: 'streamed reasoning ',
      approvals: [
        {
          proposal_id: 'proposal-1',
        },
      ],
      sources: [buildSource()],
      formulas: { runway_math: '100-20' },
      parts: [
        { type: 'text', text: 'committed narrative ' },
        { type: 'ref', fact_id: 'fact-1' },
      ],
    })
    expect(result.current.chatHistory[1]?.thinkingSteps).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ type: 'reasoning_delta', text: 'streamed reasoning ' }),
        expect.objectContaining({ type: 'log', action: 'Calling quant_scan' }),
        expect.objectContaining({ type: 'log', action: 'Completed quant_scan' }),
        expect.objectContaining({ type: 'log', action: 'Found source: Runway report' }),
      ])
    )

    const reasoningIndex = result.current.actions.findIndex((action) => action.type === 'append_reasoning_text')
    const commitIndex = result.current.actions.findIndex((action) => action.type === 'commit_assistant_done')
    const markCompleteIndex = result.current.actions.findIndex((action) => action.type === 'mark_sse_complete')

    expect(reasoningIndex).toBeGreaterThanOrEqual(0)
    expect(commitIndex).toBeGreaterThan(reasoningIndex)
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
      streamCalls[0].onText?.({ text: 'stale text' })
      streamCalls[0].onDone?.(buildDone('stale result '))
    })

    await waitFor(() => {
      expect(
        result.current.actions.some(
          (action) => action.type === 'mark_sse_complete' && action.messageId === loadingMessageId
        )
      ).toBe(true)
    })

    expect(result.current.refreshCount).toBe(0)
    expect(result.current.actions.some((action) => action.type === 'remove_loading_message')).toBe(false)
    expect(result.current.chatHistory).toHaveLength(2)
    expect(result.current.chatHistory[1]).toMatchObject({
      id: loadingMessageId,
      role: 'strategist',
      isLoading: true,
      sseComplete: true,
      content: '',
      parts: [],
    })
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
          (action) => action.type === 'remove_loading_message' && action.messageId === firstLoadingMessageId
        )
      ).toBe(true)
      expect(
        result.current.actions.some(
          (action) => action.type === 'mark_sse_complete' && action.messageId === firstLoadingMessageId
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
      options.onError?.({ detail: 'Boom' })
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
      approvals: [],
    })
    expect(result.current.actions.map((action) => action.type)).toEqual(
      expect.arrayContaining(['commit_assistant_error', 'mark_sse_complete'])
    )
  })
})
