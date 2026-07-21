import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatStreamProvider, useChatStream } from '../ChatStreamProvider'

const telemetryMocks = vi.hoisted(() => ({ captureTelemetryEvent: vi.fn() }))

vi.mock('@/lib/telemetry', () => telemetryMocks)

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null
    static instances: FakeChatWsClient[] = []

    handlers: Record<string, (...args: unknown[]) => void> = {}
    status: 'idle' | 'connecting' | 'open' | 'closed' = 'idle'

    constructor() {
      FakeChatWsClient.latest = this
      FakeChatWsClient.instances.push(this)
    }

    setHandlers(handlers: Record<string, (...args: unknown[]) => void>) {
      this.handlers = handlers
    }

    connect = vi.fn(async () => {
      this.status = 'open'
      this.handlers.onStatusChange?.('open')
    })
    close = vi.fn(() => {
      this.status = 'closed'
      this.handlers.onStatusChange?.('closed')
    })
    send = vi.fn()
    getStatus = vi.fn(() => this.status)
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    resetAllSessionState = vi.fn()

    emitEnvelope(envelope: RuntimeEnvelope) {
      this.handlers.onEnvelope?.(envelope)
    }

    emitTransient(event: RuntimeStreamEvent) {
      this.handlers.onTransientEvent?.(event)
    }

    replayComplete(seq = 0, source: 'events' | 'legacy' = 'events') {
      this.handlers.onReplayComplete?.(seq, source)
    }

    reconnecting() {
      this.status = 'connecting'
      this.handlers.onStatusChange?.('connecting')
    }
  }

  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsClient: wsMocks.FakeChatWsClient,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-1' }, status: 'authed' }),
}))

const wrapper = ({ children }: { children: ReactNode }) => (
  <ChatStreamProvider>{children}</ChatStreamProvider>
)

let seq = 0
const env = (event: RuntimeStreamEvent): RuntimeEnvelope => ({ globalSeq: ++seq, event })

const runStarted = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_started", "run_id": "${runId}", "sequence": 0,
    "graph": "vestry_langgraph", "input": "historical question", "thread_id": "session-1", "metadata": {}
  }`)

const runCompleted = (
  runId: string,
  usage: {
    input_tokens: number
    cached_input_tokens: number
    output_tokens: number
    reasoning_tokens: number
  } | null = null,
  providerModel: string | null = null
): RuntimeStreamEvent =>
  ({
    event: 'run_completed',
    run_id: runId,
    sequence: 1,
    output: {
      ...attributedAnswerFixture('historical answer'),
      artifacts: [],
      usage,
      duration_ms: null,
      provider_model: providerModel,
    },
  }) as RuntimeStreamEvent

const runFailed = (
  runId: string,
  code = 'CHAT_STREAM_FAILED',
  usage: {
    input_tokens: number
    cached_input_tokens: number
    output_tokens: number
    reasoning_tokens: number
  } | null = null,
  providerModel: string | null = null
): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_failed", "run_id": "${runId}", "sequence": 1,
    "error": { "code": "${code}", "message": "failed", "retryable": false,
      "details": ${code === 'TURN_ABORTED' ? '{"reason":"interrupted"}' : '{}'} },
    "usage": ${JSON.stringify(usage)}, "provider_model": ${JSON.stringify(providerModel)}
  }`)

describe('ChatStreamProvider (event-sourced store)', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
    wsMocks.FakeChatWsClient.instances = []
    telemetryMocks.captureTelemetryEvent.mockReset()
    seq = 0
  })

  it('reports a background completion once with the full token and model dimensions', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-a')
    })
    const sessionAClient = wsMocks.FakeChatWsClient.instances[0]
    act(() => {
      sessionAClient.replayComplete(0)
      sessionAClient.emitEnvelope(env(runStarted('background-run')))
      result.current.connect('session-b')
      sessionAClient.emitEnvelope(
        env(
          runCompleted(
            'background-run',
            {
              input_tokens: 120,
              cached_input_tokens: 80,
              output_tokens: 40,
              reasoning_tokens: 10,
            },
            'glm-5.2'
          )
        )
      )
      sessionAClient.emitEnvelope(
        env(
          runCompleted(
            'background-run',
            {
              input_tokens: 120,
              cached_input_tokens: 80,
              output_tokens: 40,
              reasoning_tokens: 10,
            },
            'glm-5.2'
          )
        )
      )
    })

    expect(telemetryMocks.captureTelemetryEvent).toHaveBeenCalledWith('chat_run_started')
    expect(telemetryMocks.captureTelemetryEvent).toHaveBeenCalledWith('chat_run_completed', {
      result: 'completed',
      input_tokens: 120,
      cached_input_tokens: 80,
      output_tokens: 40,
      reasoning_tokens: 10,
      provider_model: 'glm-5.2',
    })
    expect(
      telemetryMocks.captureTelemetryEvent.mock.calls.filter(
        ([name]) => name === 'chat_run_completed'
      )
    ).toHaveLength(1)
  })

  it('does not report historical replay and maps an aborted live run to cancellation', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.emitEnvelope(env(runStarted('historical-run')))
      client?.emitEnvelope(env(runCompleted('historical-run')))
      client?.replayComplete(2)
      client?.emitEnvelope(env(runStarted('live-run')))
      client?.emitEnvelope(
        env(
          runFailed(
            'live-run',
            'TURN_ABORTED',
            {
              input_tokens: 20,
              cached_input_tokens: 5,
              output_tokens: 2,
              reasoning_tokens: 1,
            },
            'grok-4.3-latest'
          )
        )
      )
    })

    expect(telemetryMocks.captureTelemetryEvent).not.toHaveBeenCalledWith(
      'chat_run_completed',
      expect.anything()
    )
    expect(telemetryMocks.captureTelemetryEvent).toHaveBeenCalledWith('chat_run_cancelled', {
      result: 'user_cancelled',
      error_code: 'TURN_ABORTED',
      input_tokens: 20,
      cached_input_tokens: 5,
      output_tokens: 2,
      reasoning_tokens: 1,
      provider_model: 'grok-4.3-latest',
    })
  })

  it('does not treat a replayed completed run as active', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest

    // Replayed (buffered) events: a completed run produces no active run.
    act(() => {
      client?.emitEnvelope(env(runStarted('historical-run')))
      client?.emitEnvelope(env(runCompleted('historical-run')))
      client?.replayComplete(10)
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBeNull()
    expect(result.current.store.getSnapshot('session-1').isProcessing).toBe(false)

    // A live run after replay completes becomes the active run.
    act(() => {
      client?.emitEnvelope(env(runStarted('live-run')))
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBe('live-run')
  })

  it('correlates the first preview paint with the client turn', () => {
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      callback(performance.now())
      return 1
    })
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.replayComplete(0)
      result.current.sendUserTurn({
        op: 'user_turn',
        query: 'hi',
        model_profile_id: 'glm-5.2-effort-high',
        client_turn_id: 'turn-1',
      })
    })

    expect(client?.send).toHaveBeenCalledWith(
      expect.objectContaining({
        op: 'user_turn',
        client_turn_id: 'turn-1',
        client_sent_at_ms: expect.any(Number),
      })
    )

    act(() => {
      client?.emitEnvelope(
        env({
          ...runStarted('run-1'),
          metadata: { client_turn_id: 'turn-1' },
        })
      )
      client?.emitTransient({
        event: 'answer_preview_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: '你好',
      })
    })

    expect(client?.send).toHaveBeenLastCalledWith({
      op: 'latency_observation',
      run_id: 'run-1',
      client_turn_id: 'turn-1',
      milestone: 'browser_first_preview_paint',
      elapsed_ms: expect.any(Number),
    })
    vi.unstubAllGlobals()
  })

  it('keeps a replayed run active when replay ends before a terminal event', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.emitEnvelope(env(runStarted('in-flight-run')))
    })

    // Still buffered during replay → not yet active.
    expect(result.current.store.getSnapshot('session-1').activeRunId).toBeNull()

    act(() => {
      client?.replayComplete(10)
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBe('in-flight-run')
    expect(result.current.store.getSnapshot('session-1').isProcessing).toBe(true)
  })

  it('invalidates the shared session list when persisted attention arrives', () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated, { once: true })
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.replayComplete(0)
      client?.emitEnvelope(env(runStarted('live-run')))
      client?.emitEnvelope(env(runCompleted('live-run')))
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
  })

  it('keeps an in-flight session resident after switching and ingests its completion', () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-a')
    })
    const sessionAClient = wsMocks.FakeChatWsClient.instances[0]
    act(() => {
      sessionAClient.replayComplete(0)
      sessionAClient.emitEnvelope(env(runStarted('background-run')))
      result.current.connect('session-b')
    })

    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(2)
    expect(sessionAClient.close).not.toHaveBeenCalled()

    act(() => {
      sessionAClient.emitEnvelope(env(runCompleted('background-run')))
    })

    expect(result.current.store.getSnapshot('session-a').isProcessing).toBe(false)
    expect(invalidated).toHaveBeenCalledTimes(1)
    expect(sessionAClient.close).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('coalesces historical attention events into one invalidation after replay', () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.emitEnvelope(env(runStarted('historical-run-1')))
      client?.emitEnvelope(env(runCompleted('historical-run-1')))
      client?.emitEnvelope(env(runStarted('historical-run-2')))
      client?.emitEnvelope(env(runCompleted('historical-run-2')))
    })

    expect(invalidated).not.toHaveBeenCalled()

    act(() => {
      client?.replayComplete(4)
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('coalesces missed attention events replayed by an automatic reconnect', () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.replayComplete(0)
      client?.reconnecting()
      client?.emitEnvelope(env(runStarted('missed-run-1')))
      client?.emitEnvelope(env(runCompleted('missed-run-1')))
      client?.emitEnvelope(env(runStarted('missed-run-2')))
      client?.emitEnvelope(env(runCompleted('missed-run-2')))
    })

    expect(invalidated).not.toHaveBeenCalled()

    act(() => {
      client?.replayComplete(4)
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('falls back to legacy hydration when replay reports a legacy transcript', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.replayComplete(0, 'legacy')
    })

    const snap = result.current.store.getSnapshot('session-1')
    expect(snap.hydrationSource).toBe('legacy')
    expect(snap.historyReady).toBe(false)
  })
})
