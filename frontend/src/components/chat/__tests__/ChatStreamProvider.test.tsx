import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatStreamProvider, useChatStream } from '../ChatStreamProvider'

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null

    handlers: Record<string, unknown> = {}

    constructor() {
      FakeChatWsClient.latest = this
    }

    setHandlers(handlers: Record<string, unknown>) {
      this.handlers = handlers
    }

    connect = vi.fn()
    close = vi.fn()
    send = vi.fn()
    getLastSeq = vi.fn(() => 0)

    emit(event: unknown) {
      const handler = this.handlers.onEvent as ((event: unknown) => void) | undefined
      handler?.(event)
    }

    replayComplete(seq = 0) {
      const handler = this.handlers.onReplayComplete as ((seq: number) => void) | undefined
      handler?.(seq)
    }
  }

  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsClient: wsMocks.FakeChatWsClient,
}))

const wrapper = ({ children }: { children: ReactNode }) => (
  <ChatStreamProvider>{children}</ChatStreamProvider>
)

const runStarted = (runId: string) => ({
  event: 'run_started',
  // biome-ignore lint/style/useNamingConvention: runtime event schema uses snake_case.
  run_id: runId,
  sequence: 0,
  node: null,
  graph: 'vestry_langgraph',
  input: 'historical question',
  // biome-ignore lint/style/useNamingConvention: runtime event schema uses snake_case.
  thread_id: 'session-1',
})

const runCompleted = (runId: string) => ({
  event: 'run_completed',
  // biome-ignore lint/style/useNamingConvention: runtime event schema uses snake_case.
  run_id: runId,
  sequence: 1,
  node: null,
  output: {
    answer: {
      format: 'markdown',
      text: 'historical answer',
      visibility: 'user',
    },
  },
})

describe('ChatStreamProvider', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
  })

  it('does not treat replayed historical events as an active run', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const client = wsMocks.FakeChatWsClient.latest

    act(() => {
      result.current.connect('session-1', 0)
    })

    act(() => {
      client?.emit(runStarted('historical-run'))
    })

    expect(result.current.activeRunId).toBeNull()
    expect(result.current.getActiveRun('session-1')).toBeNull()

    act(() => {
      client?.emit(runCompleted('historical-run'))
      client?.replayComplete(10)
      client?.emit(runStarted('live-run'))
    })

    expect(result.current.activeRunId).toBe('live-run')
    expect(result.current.getActiveRun('session-1')?.runId).toBe('live-run')
  })

  it('publishes a replayed run only if replay ends before a terminal event', () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const client = wsMocks.FakeChatWsClient.latest

    act(() => {
      result.current.connect('session-1', 0)
      client?.emit(runStarted('in-flight-run'))
    })

    expect(result.current.activeRunId).toBeNull()

    act(() => {
      client?.replayComplete(10)
    })

    expect(result.current.activeRunId).toBe('in-flight-run')
    expect(result.current.getActiveRun('session-1')?.events).toHaveLength(1)
  })
})
