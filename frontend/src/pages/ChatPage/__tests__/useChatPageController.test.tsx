/**
 * useChatPageController (VES-168 event-sourcing rewrite).
 *
 * The controller is now a pure subscriber to the resident
 * {@link ChatTranscriptStore} exposed by {@link ChatStreamProvider}. It no
 * longer REST-loads history on mount — transcripts arrive via WS replay — and,
 * critically, switching/creating/deleting sessions must NOT interrupt an
 * in-flight server run (`b-no-session-switch-interrupt`). REST `/history`
 * survives only as the legacy fallback driven by `transcript_source: "legacy"`.
 */

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MODEL_STORAGE_KEY, SESSION_STORAGE_KEY, scopedChatStorageKey } from '../chatStreamUtils'

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

const mocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  requestScrollToActiveMessage: vi.fn(),
  scrollTranscriptToBottom: vi.fn(),
  handleScroll: vi.fn(),
  invalidateLedgerDerivedQueries: vi.fn(),
  captureTelemetryEvent: vi.fn(),
}))

const authMocks = vi.hoisted(() => ({
  state: {
    me: { id: 'user-1', username: 'user-1', displayName: null },
    status: 'authed',
  },
}))

class FakeApiError extends Error {
  status: number
  body: unknown
  constructor(status: number, body: unknown) {
    super('api-error')
    this.status = status
    this.body = body
  }
}

vi.mock('@/shared/api', () => ({
  customFetch: mocks.customFetch,
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ApiError: FakeApiError,
}))

vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: mocks.invalidateLedgerDerivedQueries,
}))

vi.mock('@/lib/telemetry', () => ({
  captureTelemetryEvent: mocks.captureTelemetryEvent,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authMocks.state,
}))

vi.mock('../chatModelSelection', () => ({
  // Chat is GLM-only: mirror the real module's allowlist + default.
  // biome-ignore lint/style/useNamingConvention: mock must match the exported constant.
  DEFAULT_CHAT_MODEL_ID: 'glm-5.2-effort-high',
  isAllowedChatModelId: (modelId: string) =>
    modelId.startsWith('glm') || modelId.startsWith('glm-5.'),
  getModelById: (modelId: string) => ({
    id: modelId,
    provider: modelId.startsWith('gemini')
      ? 'gemini'
      : modelId.startsWith('glm')
        ? 'glm'
        : 'xai',
    providerModel: modelId.startsWith('glm') ? 'glm-5.2' : 'grok-4.3-latest',
  }),
  providerOptionsForChatModel: (modelId: string) => {
    if (!modelId.startsWith('glm')) return undefined
    if (modelId === 'glm-thinking-max') return { thinking: true, reasoning_effort: 'max' as const }
    if (modelId === 'glm-thinking') return { thinking: true, reasoning_effort: 'high' as const }
    return { thinking: false }
  },
}))

vi.mock('../useChatScroll', () => ({
  useChatScroll: () => ({
    activeMessageRef: { current: null },
    messagesEndRef: { current: null },
    tailSpacerRef: { current: null },
    scrollContainerRef: { current: null },
    handleScroll: mocks.handleScroll,
    handleUserScrollIntent: vi.fn(),
    requestScrollToActiveMessage: mocks.requestScrollToActiveMessage,
    scrollTranscriptToBottom: mocks.scrollTranscriptToBottom,
  }),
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
    resetAllSessionState = vi.fn()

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

// Imported after the ws mock so the provider picks up the fake client.
import { ChatStreamProvider } from '@/components/chat/ChatStreamProvider'

let seq = 0
const env = (event: RuntimeStreamEvent): RuntimeEnvelope => ({ globalSeq: ++seq, event })

const runStarted = (runId: string, input: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_started", "run_id": "${runId}", "sequence": 0,
    "graph": "vestry_langgraph", "input": "${input}", "thread_id": "s", "metadata": {}
  }`)

const runCompleted = (runId: string, text: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_completed", "run_id": "${runId}", "sequence": 1,
    "output": {
      "answer": { "format": "markdown", "text": "${text}", "visibility": "user" },
      "evidence": { "records": [], "provenance": [] },
      "artifacts": [], "usage": null, "duration_ms": null
    }
  }`)

const runCompletedWithUsage = (runId: string, text: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_completed", "run_id": "${runId}", "sequence": 1,
    "output": {
      "answer": { "format": "markdown", "text": "${text}", "visibility": "user" },
      "evidence": { "records": [], "provenance": [] },
      "artifacts": [],
      "usage": { "input_tokens": 12345, "output_tokens": 678, "reasoning_tokens": 90 },
      "duration_ms": null
    }
  }`)

const buildHistoryItem = () => ({
  id: 'hist-1',
  query: 'stored question',
  created_at: '2026-03-24T00:00:00Z',
  response_summary: 'Stored answer',
  source_urls: [],
  references: [],
  formulas: {},
  parts: [{ type: 'text', text: 'Stored answer' }],
  facts: [],
  formula_fact_ids: {},
})

let storage: Record<string, string> = {}
let queryClient: QueryClient

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={queryClient}>
    <MemoryRouter initialEntries={['/chat']}>
      <ChatStreamProvider>{children}</ChatStreamProvider>
    </MemoryRouter>
  </QueryClientProvider>
)

const sentOps = () => wsMocks.FakeChatWsClient.latest?.send.mock.calls.map((c) => c[0]) ?? []
const client = () => wsMocks.FakeChatWsClient.latest

describe('useChatPageController (event-sourced subscriber)', () => {
  beforeEach(() => {
    storage = {}
    authMocks.state.me = { id: 'user-1', username: 'user-1', displayName: null }
    authMocks.state.status = 'authed'
    seq = 0
    wsMocks.FakeChatWsClient.latest = null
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
    mocks.customFetch.mockReset()
    mocks.requestScrollToActiveMessage.mockReset()
    mocks.scrollTranscriptToBottom.mockReset()
    mocks.captureTelemetryEvent.mockReset()
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('falls back to the supported default for an unsupported stored model', async () => {
    storage[MODEL_STORAGE_KEY] = 'deepseek-chat'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-high')
  })

  it('falls back to the GLM default for retired non-GLM model ids', async () => {
    storage[MODEL_STORAGE_KEY] = 'reasoning'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-high')
  })

  it('accepts a stored GLM 5.1 model preference', async () => {
    storage[MODEL_STORAGE_KEY] = 'glm-5.1-thinking'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.1-thinking')
  })

  it('accepts a stored GLM model preference', async () => {
    storage[MODEL_STORAGE_KEY] = 'glm-thinking'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-thinking')
  })

  it('accepts a stored GLM max-effort model preference', async () => {
    storage[MODEL_STORAGE_KEY] = 'glm-thinking-max'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-thinking-max')
  })

  it('starts a fresh session ready and empty when no session is stored', async () => {
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(result.current.isEmptySession).toBe(true)
    })
    expect(result.current.chatHistory).toEqual([])
  })

  it('allocates a brand-new session id when deep-linked with ?new=1 (history New session)', async () => {
    // A stored session exists and the history page navigates to /chat?new=1.
    // Reusing the stored id here would reset+rebind the SAME conversation, so
    // "New session" appears to do nothing (the reported bug).
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'

    const freshWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat?new=1']}>
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper: freshWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalled()
    })

    const boundIds = client()?.connect.mock.calls.map((call) => call[0] as string) ?? []
    expect(boundIds.length).toBeGreaterThan(0)
    for (const id of boundIds) {
      expect(id).not.toBe('old-session')
    }
    // The bound session is a fresh UUID, not the stored conversation.
    expect(boundIds[boundIds.length - 1]).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-/)
  })

  it('starts a new session when navigated to ?new=1 while ALREADY mounted (sidebar New)', async () => {
    // Reproduces the reported bug: on /chat the sidebar "New session" navigates
    // to /chat?new=1 WITHOUT remounting ChatPage, so a once-only initial-bind
    // guard would swallow ?new=1 and leave the same conversation on screen.
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'

    let navigateTo: ((to: string) => void) | null = null
    const NavGrabber = () => {
      navigateTo = useNavigate()
      return null
    }
    const mountedWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <NavGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper: mountedWrapper })

    // Initial bind restores the stored conversation.
    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('old-session', expect.anything())
    })
    const previousClient = client()

    // Sidebar "New session" navigates to ?new=1 on the still-mounted page.
    act(() => {
      navigateTo?.('/chat?new=1')
    })

    await waitFor(() => {
      expect(client()).not.toBe(previousClient)
      expect(client()?.connect).toHaveBeenCalled()
    })
    const newBoundId = client()?.connect.mock.calls.at(-1)?.[0] as string
    expect(newBoundId).not.toBe('old-session')
    expect(newBoundId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-/)
  })

  it('prefills the composer from ?new=1&prefill= without draft restore wiping it', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    const prefill = 'Help me set a monthly budget for this month.'

    const prefillWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter
          initialEntries={[`/chat?new=1&prefill=${encodeURIComponent(prefill)}`]}
        >
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: prefillWrapper })

    await waitFor(() => {
      expect(result.current.input).toBe(prefill)
    })
    expect(result.current.sessionId).not.toBe('old-session')
    expect(result.current.composerFocusKey).toBeGreaterThan(0)
  })

  it('binds the requested standard Chat session from an automation deep-link', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'

    const deepLinkWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat?session=automation-session']}>
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: deepLinkWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('automation-session', expect.anything())
    })
    expect(result.current.sessionId).toBe('automation-session')
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')]).toBe('automation-session')
    expect(client()?.connect).not.toHaveBeenCalledWith('old-session', expect.anything())
  })

  it('switches to a session deep-link while Chat is already mounted', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    let navigateTo: ((to: string) => void) | null = null
    const NavGrabber = () => {
      navigateTo = useNavigate()
      return null
    }
    const mountedWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <NavGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: mountedWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('old-session', expect.anything())
    })
    act(() => {
      navigateTo?.('/chat?session=automation-session')
    })
    await waitFor(() => {
      expect(result.current.sessionId).toBe('automation-session')
    })
    expect(client()?.connect).toHaveBeenLastCalledWith('automation-session', expect.anything())
  })

  it('rebuilds a stored session from replayed events (no REST history call)', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'ev-session'
    mocks.customFetch.mockResolvedValue([])

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.emitEnvelope(env(runStarted('run-1', 'stored question')))
      client()?.emitEnvelope(env(runCompleted('run-1', 'Stored answer')))
      client()?.replayComplete(2, 'events')
    })

    await waitFor(() => {
      expect(result.current.chatHistory.map((m) => m.role)).toEqual(['user', 'strategist'])
    })
    expect(result.current.chatHistory[0].content).toBe('stored question')
    // No REST /history fetch for an event-sourced session.
    expect(mocks.customFetch).not.toHaveBeenCalledWith(
      expect.stringContaining('/history'),
      expect.anything()
    )
  })

  it('adds completed run token usage to product telemetry', async () => {
    mocks.customFetch.mockResolvedValue({})
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.emitEnvelope(env(runStarted('usage-run', 'measure this run')))
    })
    await waitFor(() => {
      expect(result.current.isProcessing).toBe(true)
    })

    act(() => {
      client()?.emitEnvelope(env(runCompletedWithUsage('usage-run', 'Measured answer')))
    })

    await waitFor(() => {
      expect(mocks.captureTelemetryEvent).toHaveBeenCalledWith('chat_run_completed', {
        result: 'completed',
        input_tokens: 12_345,
        output_tokens: 678,
        reasoning_tokens: 90,
      })
    })
  })

  it('advances the durable read cursor through the attention event rendered by replay', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'read-session'
    mocks.customFetch.mockResolvedValue({
      session_id: 'read-session',
      last_read_global_seq: 2,
      latest_attention_global_seq: 2,
      is_unread: false,
    })

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.emitEnvelope(env(runStarted('read-run', 'stored question')))
      client()?.emitEnvelope(env(runCompleted('read-run', 'Stored answer')))
      client()?.replayComplete(2, 'events')
    })

    await waitFor(() => {
      expect(mocks.customFetch).toHaveBeenCalledWith('/agents/sessions/read-session/read-state', {
        method: 'PUT',
        body: { through_global_seq: 2 },
      })
    })
  })

  it('retries a rendered read cursor after a transient persistence failure', async () => {
    vi.useFakeTimers()
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'retry-read-session'
    mocks.customFetch
      .mockRejectedValueOnce(new TypeError('Network request failed'))
      .mockResolvedValue({ is_unread: false })

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.emitEnvelope(env(runStarted('retry-read-run', 'stored question')))
      client()?.emitEnvelope(env(runCompleted('retry-read-run', 'Stored answer')))
      client()?.replayComplete(2, 'events')
    })
    await act(async () => {})

    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000)
    })
    expect(mocks.customFetch).toHaveBeenCalledTimes(2)
  })

  it('does not retry a rendered read cursor after a terminal client error', async () => {
    vi.useFakeTimers()
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'missing-read-session'
    mocks.customFetch.mockRejectedValue(new FakeApiError(404, { detail: 'Session not found' }))

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.emitEnvelope(env(runStarted('missing-read-run', 'stored question')))
      client()?.emitEnvelope(env(runCompleted('missing-read-run', 'Stored answer')))
      client()?.replayComplete(2, 'events')
    })
    await act(async () => {})

    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120_000)
    })
    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
  })

  it('falls back to REST /history when replay reports a legacy transcript', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'legacy-session'
    mocks.customFetch.mockImplementation((url: string) => {
      if (url.includes('/history')) {
        return Promise.resolve([buildHistoryItem()])
      }
      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.replayComplete(0, 'legacy')
    })

    await waitFor(() => {
      expect(result.current.chatHistory.length).toBeGreaterThan(0)
    })
    expect(mocks.customFetch).toHaveBeenCalledWith('/agents/sessions/legacy-session/history')
    expect(result.current.chatHistory[0].content).toBe('stored question')
  })

  it('handleNewSession resets to a fresh empty session without interrupting', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'ev-session'
    mocks.customFetch.mockResolvedValue([])
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(
      '11111111-1111-1111-1111-111111111111'
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.replayComplete(0, 'events')
    })

    act(() => {
      result.current.handleNewSession()
    })

    expect(result.current.sessionId).toBe('11111111-1111-1111-1111-111111111111')
    expect(result.current.chatHistory).toEqual([])
    expect(result.current.isEmptySession).toBe(true)
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')]).toBe(
      '11111111-1111-1111-1111-111111111111'
    )
    // No interrupt op was sent for a session lifecycle change.
    expect(sentOps().some((op) => (op as { op?: string }).op === 'interrupt')).toBe(false)
  })

  it('switching sessions never interrupts an in-flight run', async () => {
    mocks.customFetch.mockResolvedValue([])
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    // Kick off a turn on the current session.
    await act(async () => {
      await result.current.handleSend({ query: 'long running task', mentions: [] })
    })
    expect(result.current.isProcessing).toBe(true)

    // Switch to another session.
    act(() => {
      void result.current.handleSessionSelect('other-session')
    })

    expect(result.current.sessionId).toBe('other-session')
    expect(sentOps().some((op) => (op as { op?: string }).op === 'interrupt')).toBe(false)
    expect(client()?.connect).toHaveBeenCalledWith('other-session', expect.any(Number))
  })

  it('does not restore another user active session from the legacy global key', async () => {
    storage[SESSION_STORAGE_KEY] = 'main-user-session'
    authMocks.state.me = { id: 'demo-user', username: 'demo', displayName: null }
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(
      '22222222-2222-2222-2222-222222222222'
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('22222222-2222-2222-2222-222222222222')
    })
    expect(result.current.chatHistory).toEqual([])
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'demo-user')]).toBeUndefined()
    expect(client()?.connect).toHaveBeenCalledWith(
      '22222222-2222-2222-2222-222222222222',
      expect.any(Number)
    )
  })

  it('does not expose the legacy single-proposal approval handler', async () => {
    mocks.customFetch.mockResolvedValue([])
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current).not.toHaveProperty('handleApprovalDecision')
  })
})
