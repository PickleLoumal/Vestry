import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatStreamProvider, useChatStream } from '../ChatStreamProvider'

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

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

const runCompleted = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_completed", "run_id": "${runId}", "sequence": 1,
    "output": {
      "answer": { "format": "markdown", "text": "historical answer", "visibility": "user" },
      "evidence": { "records": [], "provenance": [] },
      "artifacts": [], "usage": null, "duration_ms": null
    }
  }`)

describe('ChatStreamProvider (event-sourced store)', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
    seq = 0
  })

  it('does not treat a replayed completed run as active', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const client = wsMocks.FakeChatWsClient.latest

    act(() => {
      result.current.connect('session-1')
    })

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

  it('keeps a replayed run active when replay ends before a terminal event', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const client = wsMocks.FakeChatWsClient.latest

    act(() => {
      result.current.connect('session-1')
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

  it('falls back to legacy hydration when replay reports a legacy transcript', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const client = wsMocks.FakeChatWsClient.latest

    act(() => {
      result.current.connect('session-1')
      client?.replayComplete(0, 'legacy')
    })

    const snap = result.current.store.getSnapshot('session-1')
    expect(snap.hydrationSource).toBe('legacy')
    expect(snap.historyReady).toBe(false)
  })
})
