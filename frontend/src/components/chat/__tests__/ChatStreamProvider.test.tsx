import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatStreamProvider, useChatStream } from '../ChatStreamProvider'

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
    wsMocks.FakeChatWsClient.instances = []
    seq = 0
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
