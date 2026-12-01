import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { ChatWsRequestError } from '@/shared/api/ws'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { act, renderHook, waitFor } from '@testing-library/react'
import { StrictMode, type ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatStreamProvider, useChatStream } from '../ChatStreamProvider'
import { ChatWindowCoordinator } from '../chatWindowCoordinator'

const authMock = vi.hoisted(() => ({ actorId: 'user-1' }))

const telemetryMocks = vi.hoisted(() => ({ captureTelemetryEvent: vi.fn(), captureTelemetryError: vi.fn() }))

vi.mock('@/lib/telemetry', () => telemetryMocks)

const parseJson = <T,>(value: string): T => JSON.parse(value) as T

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null
    static instances: FakeChatWsClient[] = []

    handlers: Record<string, (...args: unknown[]) => void> = {}
    status: 'idle' | 'connecting' | 'open' | 'closed' = 'idle'
    canonicalSeq = 0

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
    request = vi.fn(async (request: Record<string, unknown>) => {
      this.send(request)
      if (request.method === 'turn/start') {
        return {
          turn: {
            id: 'turn-1',
            items: [],
            error: null,
            status: 'inProgress',
            startedAt: null,
            completedAt: null,
          },
        }
      }
      if (request.method === 'turn/steer') {
        return {
          turnId: (request.params as { expectedTurnId: string }).expectedTurnId,
        }
      }
      if (request.method === 'thread/fork') return { thread: { id: 'fork-1' } }
      return {}
    })
    getStatus = vi.fn(() => this.status)
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    resetAllSessionState = vi.fn()

    emitEnvelope(envelope: RuntimeEnvelope) {
      if (envelope.event.event === 'run_started') {
        const notification = {
          type: 'turn/started',
          threadId: 'session-1',
          turn: {
            id: envelope.event.run_id,
            items: [],
            itemsView: 'notLoaded',
            error: null,
            status: 'inProgress',
            startedAt: null,
            completedAt: null,
            durationMs: null,
          },
        }
        this.handlers.onCanonicalNotification?.(notification, ++this.canonicalSeq)
        this.handlers.onTurnStarted?.(notification)
        const clientId = envelope.event.metadata.client_user_message_id
        if (typeof clientId === 'string') {
          const itemNotification = {
            type: 'item/started',
            threadId: 'session-1',
            turnId: envelope.event.run_id,
            startedAtMs: Date.now(),
            item: {
              type: 'userMessage',
              id: `user:${clientId}`,
              clientId,
              content: [{ type: 'text', text: envelope.event.input }],
            },
          }
          this.handlers.onCanonicalNotification?.(itemNotification, ++this.canonicalSeq)
          this.handlers.onItemStarted?.(itemNotification)
        }
      }
      if (
        envelope.event.event === 'run_completed' ||
        envelope.event.event === 'run_interrupted' ||
        envelope.event.event === 'run_failed'
      ) {
        const notification = {
          type: 'turn/completed',
          threadId: 'session-1',
          turn: {
            id: envelope.event.run_id,
            items: [],
            itemsView: 'notLoaded',
            error: null,
            status:
              envelope.event.event === 'run_completed'
                ? 'completed'
                : envelope.event.event === 'run_interrupted'
                  ? 'interrupted'
                  : 'failed',
            startedAt: null,
            completedAt: null,
            durationMs: null,
          },
        }
        this.handlers.onCanonicalNotification?.(notification, ++this.canonicalSeq)
        this.handlers.onTurnCompleted?.(notification)
      } else if (envelope.event.event !== 'run_started') {
        this.handlers.onSidecarEnvelope?.(envelope)
      }
    }

    emitCanonical(message: Record<string, unknown>, globalSeq = ++this.canonicalSeq) {
      this.handlers.onCanonicalNotification?.(message, globalSeq)
    }

    replayComplete(seq = 0, history?: { beforeSequence: number | null; hasMore: boolean }) {
      return this.handlers.onReplayComplete?.(seq, history)
    }

    reconnecting() {
      this.status = 'connecting'
      this.handlers.onStatusChange?.('connecting')
    }
  }

  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/shared/api/ws')>()
  Object.assign(wsMocks.FakeChatWsClient, { parseHistoryNotifications: actual.ChatWsClient.parseHistoryNotifications })
  return { ...actual, ChatWsClient: wsMocks.FakeChatWsClient }
})

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: authMock.actorId }, status: 'authed' }),
}))

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>
    <ChatStreamProvider>{children}</ChatStreamProvider>
  </QueryClientProvider>
)

let seq = 0
const env = (event: RuntimeStreamEvent): RuntimeEnvelope => ({
  globalSeq: ++seq,
  event,
})

const runStarted = (runId: string): RuntimeStreamEvent =>
  parseJson(`{
    "event": "run_started", "run_id": "${runId}", "sequence": 0,
    "input": "historical question", "thread_id": "session-1", "metadata": {}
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

const runInterrupted = (runId: string): RuntimeStreamEvent =>
  ({
    event: 'run_interrupted',
    run_id: runId,
    sequence: 1,
    reason: 'interrupted',
    usage: {
      input_tokens: 20,
      cached_input_tokens: 5,
      output_tokens: 2,
      reasoning_tokens: 1,
    },
    provider_model: 'grok-4.3-latest',
  }) as RuntimeStreamEvent

describe('ChatStreamProvider (event-sourced store)', () => {
  it('closes the resident socket when its ownership lease is released', async () => {
    const election = vi.spyOn(ChatWindowCoordinator.prototype, 'ensureThreadRole')
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const client = wsMocks.FakeChatWsClient.latest
    const coordinator = election.mock.contexts[0]
    if (!client || !coordinator) throw new Error('missing owner')
    await act(async () => { await coordinator.releaseThread('session-1') })
    expect(client.close).toHaveBeenCalled()
    election.mockRestore()
  })

  it('closes resident transports when the authenticated actor changes', async () => {
    const { result, rerender } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const old = wsMocks.FakeChatWsClient.latest
    if (!old) throw new Error('missing client')
    const oldStore = result.current.store
    const oldQueue = result.current.turnQueue
    authMock.actorId = 'user-2'
    rerender()
    await waitFor(() => expect(old.close).toHaveBeenCalled())
    expect(old.status).toBe('closed')
    expect(result.current.store).not.toBe(oldStore)
    expect(result.current.turnQueue).not.toBe(oldQueue)
    act(() => old.emitEnvelope(env(runStarted('old-actor-turn'))))
    expect(result.current.store.getSnapshot('session-1').isProcessing).toBe(false)
    act(() => result.current.connect('session-2'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBe(old))
    expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalledWith('session-2', 0)
  })

  it('loads an older history page through the owner without replaying live lifecycle effects', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(100, { beforeSequence: 50, hasMore: true }) })
    act(() => client.emitEnvelope(env(runStarted('live-turn'))))
    const observe = vi.spyOn(result.current.turnQueue, 'observeTurnStarted')
    const settle = vi.spyOn(result.current.turnQueue, 'settleForTransport')
    const turn = { id: 'older-turn', items: [], itemsView: 'full', error: null, startedAt: 1, completedAt: 2, durationMs: 1000 }
    client.request.mockResolvedValueOnce({
      notifications: [
        { method: 'turn/started', seq: 1, params: { threadId: 'session-1', turn: { ...turn, status: 'inProgress' } } },
        { method: 'item/started', seq: 2, params: { threadId: 'session-1', turnId: 'older-turn', startedAtMs: 1,
          item: { type: 'userMessage', id: 'older-user', clientId: null, content: [{ type: 'text', text: 'Earlier question' }] } } },
        { method: 'turn/completed', seq: 3, params: { threadId: 'session-1', turn: { ...turn, status: 'completed' } } },
      ],
      sessionState: { sessionId: 'session-1', activeTurnId: null, feedbackVotes: {}, interactions: [] },
      beforeSequence: 1, hasMore: false, historyRevision: 0,
    })
    await act(async () => { await result.current.loadOlderHistory('session-1') })
    expect(client.request).toHaveBeenCalledWith(expect.objectContaining({ method: 'thread/turns/list', params: { threadId: 'session-1', beforeSequence: 50 } }))
    const snapshot = result.current.store.getSnapshot('session-1')
    expect(snapshot.messages[0]?.content).toBe('Earlier question')
    expect(snapshot.activeRunId).toBe('live-turn')
    expect(snapshot.historyPagination).toEqual({ beforeSequence: 1, hasMore: false, isLoading: false, error: null })
    expect(observe).not.toHaveBeenCalled()
    expect(settle).not.toHaveBeenCalled()
  })

  it.each(['different session', 'changed revision'])('releases an older history request with a %s so the user can retry', async reason => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(100, { beforeSequence: 50, hasMore: true }) })
    client.request.mockResolvedValueOnce({
      historyRevision: reason === 'changed revision' ? 101 : 0,
      notifications: [], sessionState: { sessionId: reason === 'different session' ? 'wrong' : 'session-1' },
      beforeSequence: 1, hasMore: false,
    })
    await act(async () => { await result.current.loadOlderHistory('session-1') })
    expect(result.current.store.getSnapshot('session-1').historyPagination).toEqual({
      beforeSequence: 50, hasMore: true, isLoading: false, error: expect.any(String),
    })
    expect(telemetryMocks.captureTelemetryError).toHaveBeenCalledTimes(reason === 'different session' ? 1 : 0)
  })

  it('keeps the replacement cursor when a page requested before rollback arrives late', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(100, { beforeSequence: 50, hasMore: true }) })
    let deliver!: (page: object) => void
    client.request.mockImplementationOnce(() => new Promise(resolve => { deliver = resolve }))
    await act(async () => {
      const page = result.current.loadOlderHistory('session-1')
      await waitFor(() => expect(deliver).toBeDefined())
      client.handlers.onThreadReverted?.(101)
      await client.replayComplete(101, { beforeSequence: null, hasMore: false })
      deliver({ historyRevision: 0, notifications: [], sessionState: { sessionId: 'session-1' },
        beforeSequence: 25, hasMore: true })
      await page
    })
    expect(result.current.store.getSnapshot('session-1')).toMatchObject({
      historyRevision: 101, historyPagination: { beforeSequence: null, hasMore: false, isLoading: false },
    })
  })

  it.each([false, true])('validates a cross-window canonical answer before typed store ingest (malformed: %s)', (malformed) => {
    let receive: ((sessionId: string, frame: unknown) => void) | undefined
    vi.spyOn(ChatWindowCoordinator.prototype, 'subscribeFrames').mockImplementation(listener => {
      receive = listener
      return () => undefined
    })
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const store = result.current.store
    act(() => store.ingestCanonical('session-1', {
      type: 'turn/started', threadId: 'session-1',
      turn: { id: 'cross-window-run', items: [], itemsView: 'notLoaded', error: null,
        status: 'inProgress', startedAt: 1, completedAt: null, durationMs: null },
    }, 1))
    const answer = attributedAnswerFixture('Verified cross-window answer.', {
      runId: 'cross-window-run', sessionId: 'session-1',
    })
    if (malformed) answer.attribution.document_id = 'different-document'
    expect(() => act(() => receive?.('session-1', {
      kind: 'sidecar', envelope: { globalSeq: 2, event: {
        event: 'answer_document', run_id: 'cross-window-run', sequence: 1, node: null,
        ...answer, final_response_identity: { item_id: 'cross-window-answer', response_id: null,
          output_index: 0, provider_turn: 0, phase: 'final_answer' },
      } },
    }))).not.toThrow()
    const snapshot = store.getSnapshot('session-1')
    if (malformed) {
      expect(snapshot.messages.at(-1)?.document).toBeNull()
      expect(snapshot.messages.at(-1)?.content).toContain('Protocol violation')
      expect(snapshot.isProcessing).toBe(false)
    } else {
      expect(snapshot.messages.at(-1)?.document).toEqual(answer.document)
      expect(snapshot.messages.at(-1)?.content).toBe('Verified cross-window answer.')
    }
  })

  it.each(['projection version', 'class generation'] as const)('replaces an obsolete resident %s and replays through its single owner socket', async (stale) => {
    const { result, rerender } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    const previous = result.current.store
    if (stale === 'projection version') Object.defineProperty(previous, 'projectionVersion', { value: 0 })
    else Object.setPrototypeOf(previous, Object.create(null, Object.getOwnPropertyDescriptors(Object.getPrototypeOf(previous))))
    rerender()
    await waitFor(() => expect(result.current.store).not.toBe(previous))
    await waitFor(() => expect(client.connect).toHaveBeenCalledTimes(2))
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
    expect(client.resetSessionSeq).toHaveBeenCalledWith('session-1')
    await act(async () => { await client.replayComplete(0) })
    expect(result.current.store.getSnapshot('session-1').historyReady).toBe(true)
  })

  it('asks the existing owner to recover an incompatible follower replica without another socket', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    const stale = owner.result.current.store.exportReplica('session-1')
    vi.spyOn(owner.result.current.store, 'exportReplica').mockReturnValueOnce({ ...stale, projectionVersion: 0 })
    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(client.connect).toHaveBeenCalledTimes(2))
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
    await act(async () => { await client.replayComplete(0) })
    await waitFor(() => expect(follower.result.current.store.getSnapshot('session-1').historyReady).toBe(true))
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
  })

  it('lets a follower retry exhausted history through the existing owner', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.latest!
    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))
    act(() => {
      client.close()
      client.handlers.onBootstrapError?.(new ChatWsRequestError('CHAT_RECONNECT_EXHAUSTED', 'failed'))
    })
    await waitFor(() => expect(follower.result.current.store.getSnapshot('session-1').historyError).toBeTruthy())
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(client.connect).toHaveBeenCalledTimes(2))
    await act(async () => { await client.replayComplete(0) })
    await waitFor(() => expect(follower.result.current.store.getSnapshot('session-1').historyReady).toBe(true))
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
  })

  it('shares context with a consumer from another provider module generation', async () => {
    const next = await import('../ChatStreamProvider?hmr-generation=next')
    expect(next.ChatStreamProvider).not.toBe(ChatStreamProvider)
    const { result } = renderHook(() => next.useChatStream(), { wrapper })
    expect(result.current.store).toBeDefined()
  })
  it('ends failed bootstrap and rejects a waiting mutation without sending it', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest!
    const pending = result.current.submitTurn('session-1', {
      clientUserMessageId: 'waiting-on-failed-history', query: 'Do not send yet', mentions: [],
    })
    const rejected = expect(pending).rejects.toMatchObject({ code: 'CHAT_BOOTSTRAP_FAILED' })
    act(() => {
      client.close()
      client.handlers.onBootstrapError?.(new ChatWsRequestError('CHAT_BOOTSTRAP_FAILED', 'failed'))
    })
    await rejected
    expect(result.current.store.getSnapshot('session-1')).toMatchObject({
      historyReady: false, historyError: expect.any(String),
    })
    expect(client.request).not.toHaveBeenCalled()
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(result.current.store.getSnapshot('session-1').historyError).toBeNull())
  })

  it('reports progress from real transcript batches before publishing historical messages', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalled())
    const client = wsMocks.FakeChatWsClient.latest!
    const store = result.current.store
    act(() => {
      client.emitEnvelope(env(runStarted('history-run')))
      client.emitCanonical({
        type: 'item/started', threadId: 'session-1', turnId: 'history-run', startedAtMs: 1,
        item: { type: 'agentMessage', id: 'answer', phase: 'final_answer', text: '' },
      })
      for (let i = 0; i < 410; i++) {
        client.emitCanonical({
          type: 'item/agentMessage/delta', threadId: 'session-1', turnId: 'history-run',
          itemId: 'answer', delta: 'x',
        })
      }
    })
    const reportProgress = vi.fn(() => {
      expect(store.getSnapshot('session-1').historyReady).toBe(false)
    })
    await act(async () => {
      await client.handlers.onReplayComplete(client.canonicalSeq, undefined, reportProgress)
    })
    expect(reportProgress.mock.calls.length).toBeGreaterThanOrEqual(2)
    const snapshot = store.getSnapshot('session-1')
    expect(snapshot.historyReady).toBe(true)
    expect(snapshot.messages.at(-1)?.content).toBe('x'.repeat(410))
  })

  it('lets the original replay failure reach the single WebSocket reporting boundary', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const error = new TypeError('Failed stored input')
    vi.spyOn(result.current.store, 'completeReplayAsync').mockRejectedValueOnce(error)
    await expect(wsMocks.FakeChatWsClient.latest!.handlers.onReplayComplete?.(17)).rejects.toBe(error)
  })

  beforeEach(() => {
    authMock.actorId = 'user-1'
    wsMocks.FakeChatWsClient.latest = null
    wsMocks.FakeChatWsClient.instances = []
    telemetryMocks.captureTelemetryEvent.mockReset()
    telemetryMocks.captureTelemetryError.mockReset()
    seq = 0
  })

  it('reports a background completion once with the full token and model dimensions', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-a')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const sessionAClient = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await sessionAClient.replayComplete(0)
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
      run_id: 'background-run',
      session_id: 'session-a',
      result: 'completed',
    })
    expect(
      telemetryMocks.captureTelemetryEvent.mock.calls.filter(
        ([name]) => name === 'chat_run_completed'
      )
    ).toHaveLength(1)
  })

  it('does not report historical replay and reports the canonical interrupted terminal', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      client?.emitEnvelope(env(runStarted('historical-run')))
      client?.emitEnvelope(env(runCompleted('historical-run')))
      await client?.replayComplete(2)
      client?.emitEnvelope(env(runStarted('live-run')))
      client?.emitEnvelope(env(runInterrupted('live-run')))
    })

    expect(telemetryMocks.captureTelemetryEvent).not.toHaveBeenCalledWith(
      'chat_run_completed',
      expect.anything()
    )
    expect(telemetryMocks.captureTelemetryEvent).toHaveBeenCalledWith('chat_run_interrupted', {
      run_id: 'live-run',
      session_id: 'session-1',
      result: 'interrupted',
    })
  })

  it('does not treat a replayed completed run as active', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest

    // Replayed (buffered) events: a completed run produces no active run.
    await act(async () => {
      client?.emitEnvelope(env(runStarted('historical-run')))
      client?.emitEnvelope(env(runCompleted('historical-run')))
      await client?.replayComplete(10)
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBeNull()
    expect(result.current.store.getSnapshot('session-1').isProcessing).toBe(false)

    // A live run after replay completes becomes the active run.
    act(() => {
      client?.emitEnvelope(env(runStarted('live-run')))
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBe('live-run')
  })

  it('holds a follow-up behind replay while allowing an interrupt through', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest

    await act(async () => {
      await client?.replayComplete(0)
    })
    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'active-before-reconnect',
        query: 'Initial task',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
    })
    act(() => client?.reconnecting())

    let followUp: Promise<unknown>
    await act(async () => {
      followUp = result.current.submitTurn('session-1', {
        clientUserMessageId: 'follow-up-before-replay',
        query: 'Continue from history',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
      await Promise.resolve()
    })
    expect(
      client?.request.mock.calls.filter(
        ([request]) => (request as { method: string }).method === 'turn/steer'
      )
    ).toHaveLength(0)

    await act(async () => {
      await result.current.interruptTurn('session-1')
    })
    expect(client?.request).toHaveBeenCalledWith(
      expect.objectContaining({ method: 'turn/interrupt' })
    )

    await act(async () => {
      await client?.replayComplete(0)
    })
    let outcome: unknown
    await act(async () => {
      outcome = await followUp
    })
    // The interrupt pauses the queue, so the admitted follow-up remains queued
    // after the replay barrier opens instead of steering the stopped turn.
    expect(outcome).toBe('queued')
  })

  it.each(['delta', 'complete document', 'reconnected', 'lost acknowledgement'] as const)('correlates the first %s paint callback with the client turn', async (source) => {
    const frames: FrameRequestCallback[] = []
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      frames.push(callback)
      return 1
    })
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'turn-1',
        query: 'hi',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
    })

    expect(client?.request).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'turn/start',
        params: expect.objectContaining({
          clientUserMessageId: 'turn-1',
          responsesapiClientMetadata: expect.objectContaining({
            client_sent_at_ms: expect.any(String),
          }),
        }),
      })
    )

    act(() => {
      client?.emitEnvelope(
        env({
          ...runStarted('run-1'),
          metadata: { client_user_message_id: 'turn-1' },
        })
      )
      if (source !== 'complete document') {
        client?.emitCanonical({
          type: 'item/agentMessage/delta', threadId: 'session-1', turnId: 'run-1',
          itemId: 'agent-1', delta: '你好',
        })
      } else {
        client?.emitCanonical({ type: 'item/started', threadId: 'session-1', turnId: 'run-1', startedAtMs: 1,
          item: { type: 'agentMessage', id: 'agent-1', phase: 'final_answer', text: '' } })
        client?.emitEnvelope(env({ event: 'answer_document', run_id: 'run-1', sequence: 1, node: null,
          ...attributedAnswerFixture('你好', { runId: 'run-1', sessionId: 'session-1' }),
          final_response_identity: { item_id: 'agent-1', response_id: null, output_index: 0,
            provider_turn: 0, phase: 'final_answer' },
        }))
      }
    })

    if (source === 'reconnected') {
      act(() => { client?.close(); void client?.connect() })
    } else if (source === 'lost acknowledgement') {
      client?.request.mockRejectedValueOnce(new ChatWsRequestError('TRANSPORT_DISCONNECTED', 'lost acknowledgement'))
    }
    act(() => { while (frames.length) frames.shift()?.(performance.now()) })
    if (source === 'reconnected') {
      expect(client?.request).not.toHaveBeenCalledWith(expect.objectContaining({ method: 'vestry/latencyObservation' }))
      vi.unstubAllGlobals()
      return
    }

    expect(client?.request).toHaveBeenLastCalledWith(
      expect.objectContaining({
        method: 'vestry/latencyObservation',
        params: {
          runId: 'run-1',
          clientTurnId: 'turn-1',
          milestone: 'browser_first_agent_message_paint',
          elapsedMs: expect.any(Number),
        },
      })
    )
    vi.unstubAllGlobals()
  })

  it('sends plugin mentions with their canonical plugin URI', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest

    await act(async () => {
      await client?.replayComplete(0)
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'plugin-turn',
        query: 'Plan with @Goal',
        mentions: [{ type: 'plugin', id: 'goal', label_snapshot: 'Goal' }],
        files: [
          {
            id: 'statement',
            name: 'statement.csv',
            mediaType: 'text/csv',
            sourceId: 'attachment:statement',
            relativePath: 'attachments/statement.csv',
            sha256: 'a'.repeat(64),
            byteLength: 42,
            contentHref: '/agents/sessions/session-1/attachments/statement/content',
          },
        ],
        model: 'glm-5.2',
        effort: 'high',
      })
    })

    expect(client?.request).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'turn/start',
        params: expect.objectContaining({
          input: [
            { type: 'text', text: 'Plan with @Goal' },
            { type: 'mention', name: 'Goal', path: 'plugin://goal' },
            {
              type: 'file',
              id: 'statement',
              name: 'statement.csv',
              mediaType: 'text/csv',
              sourceId: 'attachment:statement',
              relativePath: 'attachments/statement.csv',
              sha256: 'a'.repeat(64),
              byteLength: 42,
              contentHref: '/agents/sessions/session-1/attachments/statement/content',
            },
          ],
        }),
      })
    )
  })

  it('keeps multiple queued inputs and promotes one exact item to steer', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.replayComplete(0)
    })

    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'initial',
        query: 'Initial task',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
      await Promise.resolve()
    })
    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'queued-1',
        query: 'UI details',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'queued-2',
        query: 'Multiple queue support',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
    })

    expect(result.current.turnQueue.snapshot('session-1').queuedMessages).toBe(2)
    expect(
      wsMocks.FakeChatWsClient.latest?.request.mock.calls.filter(
        ([request]) => (request as { method: string }).method === 'turn/steer'
      )
    ).toHaveLength(0)

    await act(async () => {
      expect(await result.current.steerQueuedTurn('session-1', 'queued-2')).toBe(true)
    })
    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      pendingSteers: 1,
      queuedMessages: 1,
      items: [
        expect.objectContaining({
          submission: expect.objectContaining({
            clientUserMessageId: 'queued-1',
          }),
        }),
      ],
    })
    expect(
      result.current.store
        .getSnapshot('session-1')
        .messages.flatMap((message) => message.runTimeline ?? [])
        .filter(
          (item) => item.kind === 'steering_user_message' && item.clientUserMessageId === 'queued-2'
        )
    ).toHaveLength(1)

    const startedSteer = {
      type: 'item/started' as const,
      seq: 3,
      item: {
        type: 'userMessage' as const,
        id: 'turn-1:user:1',
        clientId: 'queued-2',
        content: [{ type: 'text' as const, text: 'Multiple queue support' }],
      },
      threadId: 'session-1',
      turnId: 'turn-1',
      startedAtMs: Date.now(),
    }
    act(() => {
      wsMocks.FakeChatWsClient.latest?.emitCanonical(startedSteer)
      wsMocks.FakeChatWsClient.latest?.handlers.onItemStarted?.(startedSteer)
    })
    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      pendingSteers: 1,
      queuedMessages: 1,
    })

    const completedSteer = {
      ...startedSteer,
      type: 'item/completed' as const,
      completedAtMs: Date.now(),
    }
    act(() => {
      wsMocks.FakeChatWsClient.latest?.emitCanonical(completedSteer)
      wsMocks.FakeChatWsClient.latest?.handlers.onItemCompleted?.(completedSteer)
    })
    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      pendingSteers: 0,
      queuedMessages: 1,
    })
    expect(
      result.current.store
        .getSnapshot('session-1')
        .messages.flatMap((message) => message.runTimeline ?? [])
        .filter(
          (item) => item.kind === 'steering_user_message' && item.clientUserMessageId === 'queued-2'
        )
    ).toHaveLength(1)
  })

  it('keeps queued messages after interrupt response and pauses them on terminal', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.replayComplete(0)
    })

    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'initial',
        query: 'Initial task',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'queued',
        query: 'Keep this follow-up',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
      await result.current.interruptTurn('session-1')
    })

    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      interruptPending: true,
      queuedMessages: 1,
    })

    await act(async () => {
      wsMocks.FakeChatWsClient.latest?.handlers.onTurnCompleted?.({
        type: 'turn/completed',
        threadId: 'session-1',
        turn: {
          id: 'turn-1',
          items: [],
          itemsView: 'notLoaded',
          error: null,
          status: 'interrupted',
          startedAt: null,
          completedAt: null,
          durationMs: null,
        },
      })
      await Promise.resolve()
      await Promise.resolve()
    })

    await waitFor(() =>
      expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
        interruptPending: false,
        pausedReason: 'interrupted',
        items: [
          expect.objectContaining({
            submission: expect.objectContaining({
              clientUserMessageId: 'initial',
            }),
          }),
          expect.objectContaining({
            submission: expect.objectContaining({
              clientUserMessageId: 'queued',
            }),
          }),
        ],
      })
    )
  })

  it('clears startup interrupt pending state on the empty-id acknowledgement', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.replayComplete(0)
    })
    act(() => {
      result.current.store.startLocalTurn('session-1', {
        requestId: 'startup-message',
        query: 'Starting request',
        mentions: [],
      })
    })

    await act(async () => {
      await result.current.interruptTurn('session-1')
    })

    const interrupt = wsMocks.FakeChatWsClient.latest?.request.mock.calls.find(
      ([request]) => request.method === 'turn/interrupt'
    )?.[0]
    expect(interrupt).toMatchObject({
      params: { threadId: 'session-1', turnId: '' },
    })
    expect(result.current.turnQueue.snapshot('session-1').interruptPending).toBe(false)
  })

  it('settles a stale local turn when interrupt reports no active server turn', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.replayComplete(0)
    })

    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'stale-turn-message',
        query: 'Old task',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
    })
    act(() => wsMocks.FakeChatWsClient.latest?.emitEnvelope(env(runStarted('turn-1'))))

    wsMocks.FakeChatWsClient.latest?.request.mockRejectedValueOnce(
      new ChatWsRequestError('-32600', 'no active turn to interrupt')
    )
    await act(async () => {
      await result.current.interruptTurn('session-1')
    })

    expect(result.current.store.getSnapshot('session-1')).toMatchObject({
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: 'interrupted',
    })
    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      activeTurnId: null,
      interruptPending: false,
      pausedReason: 'interrupted',
    })
  })

  it('keeps a replayed run active when replay ends before a terminal event', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.emitEnvelope(env(runStarted('in-flight-run')))
      client?.handlers.onSessionState?.({
        thread_id: 'session-1',
        active_tip_turn_id: 'in-flight-run',
        active_turn_id: 'in-flight-run',
        interactions: [],
        feedback_votes: {},
      })
    })

    // Still buffered during replay → not yet active.
    expect(result.current.store.getSnapshot('session-1').activeRunId).toBeNull()

    await act(async () => {
      await client?.replayComplete(10)
    })

    expect(result.current.store.getSnapshot('session-1').activeRunId).toBe('in-flight-run')
    expect(result.current.store.getSnapshot('session-1').isProcessing).toBe(true)
  })

  it('invalidates the shared session list when persisted attention arrives', async () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated, {
      once: true,
    })
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
      client?.emitEnvelope(env(runStarted('live-run')))
      client?.emitEnvelope(env(runCompleted('live-run')))
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
  })

  it('keeps an in-flight session resident after switching and ingests its completion', async () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-a')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const sessionAClient = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await sessionAClient.replayComplete(0)
      sessionAClient.emitEnvelope(env(runStarted('background-run')))
      result.current.connect('session-b')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(2))
    expect(sessionAClient.close).not.toHaveBeenCalled()

    act(() => {
      sessionAClient.emitEnvelope(env(runCompleted('background-run')))
    })

    expect(result.current.store.getSnapshot('session-a').isProcessing).toBe(false)
    expect(invalidated).toHaveBeenCalledTimes(1)
    expect(sessionAClient.close).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('coalesces historical attention events into one invalidation after replay', async () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    act(() => {
      client?.emitEnvelope(env(runStarted('historical-run-1')))
      client?.emitEnvelope(env(runCompleted('historical-run-1')))
      client?.emitEnvelope(env(runStarted('historical-run-2')))
      client?.emitEnvelope(env(runCompleted('historical-run-2')))
    })

    expect(invalidated).not.toHaveBeenCalled()

    await act(async () => {
      await client?.replayComplete(4)
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('coalesces missed attention events replayed by an automatic reconnect', async () => {
    const invalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
      client?.reconnecting()
      client?.emitEnvelope(env(runStarted('missed-run-1')))
      client?.emitEnvelope(env(runCompleted('missed-run-1')))
      client?.emitEnvelope(env(runStarted('missed-run-2')))
      client?.emitEnvelope(env(runCompleted('missed-run-2')))
    })

    expect(invalidated).not.toHaveBeenCalled()

    await act(async () => {
      await client?.replayComplete(4)
    })

    expect(invalidated).toHaveBeenCalledTimes(1)
    window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, invalidated)
  })

  it('marks an empty canonical replay ready without a fallback source', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })

    act(() => {
      result.current.connect('session-1')
    })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
    })

    const snap = result.current.store.getSnapshot('session-1')
    expect(snap.hydrationSource).toBe('events')
    expect(snap.historyReady).toBe(true)
  })

  it('forwards follower mutations to the sole thread owner transport', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await client?.replayComplete(0)
    })

    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)

    await act(async () => {
      await follower.result.current.submitTurn('session-1', {
        clientUserMessageId: 'follower-message',
        query: 'forward this once',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
    })

    expect(
      client?.request.mock.calls.filter(
        ([request]) => (request as { method: string }).method === 'turn/start'
      )
    ).toHaveLength(1)
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
  })

  it.each(['TRANSPORT_DISCONNECTED', 'TRANSPORT_CLOSED', 'TRANSPORT_RESET', 'INTERNAL_ERROR'])(
    'retains one pending receipt when admission outcome is unknown: %s', async (code) => {
      const { result } = renderHook(() => useChatStream(), { wrapper })
      act(() => result.current.connect('uncertain-thread'))
      await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
      const client = wsMocks.FakeChatWsClient.latest!
      await act(async () => { await client.replayComplete(0) })
      client.request.mockRejectedValueOnce(new ChatWsRequestError(code, 'unknown receipt'))
      await act(async () => {
        expect(await result.current.submitTurn('uncertain-thread', {
          clientUserMessageId: 'uncertain-id', query: 'retain me', mentions: [], model: 'grok-4.3-latest', effort: 'high',
        })).toBe('start')
      })
      expect(result.current.turnQueue.snapshot('uncertain-thread')).toMatchObject({
        startPending: false, pausedReason: 'sendFailed',
      })
      expect(result.current.turnQueue.recoverAfterReplay('uncertain-thread')).toBeNull()
    }
  )

  it('exposes an explicit request-queue rejection as failed instead of uncertain', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('rejected-thread'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    client.request.mockRejectedValueOnce(new ChatWsRequestError('CHAT_REQUEST_QUEUE_FULL', 'full'))
    await act(async () => {
      expect(await result.current.submitTurn('rejected-thread', {
        clientUserMessageId: 'rejected-id', query: 'retained once', mentions: [], model: 'grok-4.3-latest', effort: 'high',
      })).toBe('failed')
    })
    expect(result.current.turnQueue.snapshot('rejected-thread')).toMatchObject({
      startPending: false, pausedReason: 'sendFailed',
    })
  })

  it('makes a missing owner receipt retryable without posting a duplicate after replay', async () => {
    const { ChatWindowCoordinator } = await import('../chatWindowCoordinator')
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('owner-reply-lost'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    vi.spyOn(ChatWindowCoordinator.prototype, 'requestIntent')
      .mockRejectedValueOnce(new Error('Owner reply was lost'))
    await act(async () => {
      expect(await result.current.submitTurn('owner-reply-lost', {
        clientUserMessageId: 'stable-uncertain-id', query: 'keep this intent', mentions: [],
        model: 'grok-4.3-latest', effort: 'high',
      })).toBe('start')
    })
    expect(result.current.turnQueue.snapshot('owner-reply-lost').startPending).toBe(false)
    expect(client.request.mock.calls.filter(([request]) => request.method === 'turn/start')).toHaveLength(0)
    await act(async () => { await client.replayComplete(0) })
    expect(client.request.mock.calls.filter(([request]) => request.method === 'turn/start')).toHaveLength(0)
    expect(result.current.turnQueue.snapshot('owner-reply-lost')).toMatchObject({ pausedReason: 'sendFailed', items: [expect.objectContaining({ submission: expect.objectContaining({ clientUserMessageId: 'stable-uncertain-id' }) })] })
  })

  it('does not recreate a pending input when a committed turn finishes before an uncertain reply', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('completed-before-reply'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    client.request.mockImplementationOnce(async () => {
      result.current.turnQueue.observeTurnStarted('completed-before-reply', 'committed-turn', 'committed-client')
      result.current.turnQueue.settle('completed-before-reply', 'committed-turn', 'completed')
      throw new ChatWsRequestError('INTERNAL_ERROR', 'reply could not be published')
    })
    await act(async () => {
      expect(await result.current.submitTurn('completed-before-reply', {
        clientUserMessageId: 'committed-client', query: 'already committed', mentions: [],
        model: 'grok-4.3-latest', effort: 'high',
      })).toBe('start')
    })
    expect(result.current.turnQueue.snapshot('completed-before-reply')).toMatchObject({
      startPending: false, items: [], activeTurnId: null,
    })
  })

  it('consumes a replayed terminal receipt without marking its old turn active', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('replayed-receipt'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest!
    await act(async () => { await client.replayComplete(0) })
    client.request.mockResolvedValueOnce({ replayed: true, turn: {
      id: 'old-completed-turn', status: 'completed', items: [], error: null,
      startedAt: null, completedAt: null,
    } })
    await act(async () => {
      expect(await result.current.submitTurn('replayed-receipt', {
        clientUserMessageId: 'old-client-id', query: 'original input', mentions: [],
        model: 'grok-4.3-latest', effort: 'high',
      })).toBe('start')
    })
    expect(result.current.turnQueue.snapshot('replayed-receipt')).toMatchObject({
      activeTurnId: null, startPending: false, items: [],
    })
    await act(async () => { await client.replayComplete(0) })
    expect(client.request.mock.calls.filter(([request]) => request.method === 'turn/start')).toHaveLength(1)
  })

  it('forwards the selected attachment sources through the follower fork intent exactly once', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => { await client.replayComplete(0) })
    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))

    await act(async () => {
      expect(await follower.result.current.forkThread('session-1', [
        'attachment:historical-file', 'attachment:newly-staged-file',
      ])).toBe('fork-1')
    })
    const forks = client.request.mock.calls.filter(([request]) => request.method === 'thread/fork')
    expect(forks).toHaveLength(1)
    expect(forks[0][0].params).toEqual({
      threadId: 'session-1', excludeTurns: true,
      attachmentSourceIds: ['attachment:historical-file', 'attachment:newly-staged-file'],
    })
    expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1)
  })

  it('broadcasts a protocol-failed run so owner and follower both reject its late terminal', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await client?.replayComplete(0)
    })

    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))

    const started = {
      type: 'turn/started',
      threadId: 'session-1',
      turn: {
        id: 'protocol-failed-run',
        items: [],
        itemsView: 'notLoaded',
        error: null,
        status: 'inProgress',
        startedAt: null,
        completedAt: null,
        durationMs: null,
      },
    }
    act(() => client?.emitCanonical(started))
    await waitFor(() =>
      expect(follower.result.current.store.getSnapshot('session-1').activeRunId).toBe(
        'protocol-failed-run'
      )
    )

    act(() => {
      client?.handlers.onProtocolViolation?.(
        new Error('Invalid item/started contract'),
        'protocol-failed-run',
        2
      )
    })
    await waitFor(() => {
      expect(owner.result.current.store.getSnapshot('session-1').isProcessing).toBe(false)
      expect(follower.result.current.store.getSnapshot('session-1').isProcessing).toBe(false)
    })

    act(() => {
      client?.emitCanonical({
        ...started,
        type: 'turn/completed',
        turn: {
          ...started.turn,
          status: 'completed',
          completedAt: 2,
          durationMs: 1_000,
        },
      })
    })

    for (const snapshot of [
      owner.result.current.store.getSnapshot('session-1'),
      follower.result.current.store.getSnapshot('session-1'),
    ]) {
      const failedRows = snapshot.messages.filter(
        (message) =>
          message.role === 'strategist' && message.content.includes('Protocol violation:')
      )
      expect(failedRows).toHaveLength(1)
      expect(snapshot.messages.filter((message) => message.role === 'strategist')).toHaveLength(1)
      expect(snapshot.activeRunId).toBeNull()
      expect(snapshot.lastRunOutcome).toBe('failed')
    }
  })

  it('hydrates a follower that connects after protocol failure and rejects the late terminal', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await client?.replayComplete(0)
    })

    const started = {
      type: 'turn/started',
      threadId: 'session-1',
      turn: {
        id: 'protocol-failed-before-follower',
        items: [],
        itemsView: 'notLoaded',
        error: null,
        status: 'inProgress',
        startedAt: null,
        completedAt: null,
        durationMs: null,
      },
    }
    act(() => {
      client?.emitCanonical(started, 1)
      client?.handlers.onProtocolViolation?.(
        new Error('Invalid item/started contract'),
        'protocol-failed-before-follower',
        2
      )
    })
    await waitFor(() =>
      expect(owner.result.current.store.getSnapshot('session-1').lastRunOutcome).toBe('failed')
    )
    expect(owner.result.current.store.exportReplica('session-1').snapshot).toMatchObject({
      lastRunOutcome: 'failed',
    })
    expect(
      owner.result.current.store.exportReplica('session-1').runtime.protocolFailedRunIds
    ).toContain('protocol-failed-before-follower')

    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))
    await waitFor(() => {
      const snapshot = follower.result.current.store.getSnapshot('session-1')
      expect(snapshot.isProcessing).toBe(false)
      expect(snapshot.activeRunId).toBeNull()
      expect(snapshot.lastRunOutcome).toBe('failed')
      expect(
        snapshot.messages.filter(
          (message) =>
            message.role === 'strategist' && message.content.includes('Protocol violation:')
        )
      ).toHaveLength(1)
    })

    act(() => {
      client?.emitCanonical(
        {
          ...started,
          type: 'turn/completed',
          turn: {
            ...started.turn,
            status: 'completed',
            completedAt: 2,
            durationMs: 1_000,
          },
        },
        3
      )
    })

    for (const snapshot of [
      owner.result.current.store.getSnapshot('session-1'),
      follower.result.current.store.getSnapshot('session-1'),
    ]) {
      expect(snapshot.activeRunId).toBeNull()
      expect(snapshot.lastRunOutcome).toBe('failed')
      expect(snapshot.messages.filter((message) => message.role === 'strategist')).toHaveLength(1)
    }
  })

  it('projects canonical permission answers identically in the owner and follower', async () => {
    const owner = renderHook(() => useChatStream(), { wrapper })
    act(() => owner.result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.instances).toHaveLength(1))
    const client = wsMocks.FakeChatWsClient.instances[0]
    await act(async () => {
      await client?.replayComplete(0)
    })

    const follower = renderHook(() => useChatStream(), { wrapper })
    act(() => follower.result.current.connect('session-1'))
    await waitFor(() => expect(follower.result.current.status).toBe('open'))

    act(() => {
      client?.emitEnvelope(env(runStarted('permission-answer-run')))
      client?.emitEnvelope(
        env({
          event: 'tool_permission_request',
          run_id: 'permission-answer-run',
          sequence: 1,
          call_id: 'permission-answer-call',
          tool_name: 'ask_user_question',
          display: null,
          arguments: {},
          reason: 'More context is required.',
          matched_rule: 'ask-user',
        } as RuntimeStreamEvent)
      )
    })

    await waitFor(() => {
      for (const stream of [owner.result.current, follower.result.current]) {
        const permission = stream.store
          .getSnapshot('session-1')
          .messages.flatMap((message) => message.toolPermissions ?? [])
          .find((candidate) => candidate.callId === 'permission-answer-call')
        expect(permission).toMatchObject({ status: 'pending' })
      }
    })

    act(() => {
      client?.emitEnvelope(
        env({
          event: 'tool_permission_resolved',
          run_id: 'permission-answer-run',
          sequence: 2,
          call_id: 'permission-answer-call',
          tool_name: 'ask_user_question',
          display: null,
          decision: 'allow',
          reason: 'User answered.',
          matched_rule: 'user-decision',
          answers: { 'question-one': 'Checking' },
        } as RuntimeStreamEvent)
      )
    })

    await waitFor(() => {
      for (const stream of [owner.result.current, follower.result.current]) {
        const permission = stream.store
          .getSnapshot('session-1')
          .messages.flatMap((message) => message.toolPermissions ?? [])
          .find((candidate) => candidate.callId === 'permission-answer-call')
        expect(permission).toMatchObject({
          status: 'allowed',
          arguments: { answers: { 'question-one': 'Checking' } },
        })
      }
    })
  })

  it('waits for actor binding before an immediate owner intent', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    const submission = result.current.submitTurn('session-1', {
      clientUserMessageId: 'startup-race',
      query: 'send after actor binding',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    })

    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.replayComplete(0)
    })

    await expect(submission).resolves.toBe('start')
  })

  it('holds a critical steer until reconnect replay finishes', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
    })

    await act(async () => {
      await result.current.submitTurn('session-1', {
        clientUserMessageId: 'initial-critical',
        query: 'Initial task',
        mentions: [],
        model: 'grok-4.3-latest',
        effort: 'high',
      })
      result.current.turnQueue.setQueueingPreference('session-1', 'steer')
    })
    act(() => client?.handlers.onStatusChange?.('connecting'))

    const steer = result.current.submitTurn('session-1', {
      clientUserMessageId: 'critical-steer',
      query: 'Change direction now',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    })

    await act(async () => {
      await Promise.resolve()
    })
    expect(
      client?.request.mock.calls.some(
        ([request]) =>
          (
            request as {
              method: string
              params: { clientUserMessageId?: string }
            }
          ).method === 'turn/steer' &&
          (request as { params: { clientUserMessageId?: string } }).params.clientUserMessageId ===
            'critical-steer'
      )
    ).toBe(false)

    await act(async () => {
      await client?.replayComplete(0)
    })
    await expect(steer).resolves.toBe('steer')

    expect(
      client?.request.mock.calls.some(
        ([request]) =>
          (
            request as {
              method: string
              params: { clientUserMessageId?: string }
            }
          ).method === 'turn/steer' &&
          (request as { params: { clientUserMessageId?: string } }).params.clientUserMessageId ===
            'critical-steer'
      )
    ).toBe(true)
  })

  it('steers immediately when canonical state owns the active turn identity', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
    })

    const activeSubmission = {
      clientUserMessageId: 'active-message',
      query: 'Initial task',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    }
    const queuedSubmission = {
      clientUserMessageId: 'queued-steer',
      query: 'Change direction now',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    }
    act(() => {
      result.current.turnQueue.route('session-1', activeSubmission)
      result.current.turnQueue.route('session-1', queuedSubmission)
      result.current.store.startLocalTurn('session-1', {
        requestId: activeSubmission.clientUserMessageId,
        query: activeSubmission.query,
        mentions: [],
      })
      result.current.store.ingestCanonical(
        'session-1',
        {
          type: 'turn/started',
          threadId: 'session-1',
          turn: {
            id: 'canonical-active-turn',
            items: [],
            itemsView: 'notLoaded',
            error: null,
            status: 'inProgress',
            startedAt: null,
            completedAt: null,
            durationMs: null,
          },
        },
        1
      )
    })

    await expect(
      result.current.steerQueuedTurn('session-1', queuedSubmission.clientUserMessageId)
    ).resolves.toBe(true)
    expect(client?.request).toHaveBeenCalledWith(
      expect.objectContaining({
        method: 'turn/steer',
        params: expect.objectContaining({
          expectedTurnId: 'canonical-active-turn',
          clientUserMessageId: queuedSubmission.clientUserMessageId,
        }),
      })
    )
  })

  it('re-admits the same message as turn/start when a stale steer has no active turn', async () => {
    const { result } = renderHook(() => useChatStream(), { wrapper })
    act(() => result.current.connect('session-1'))
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    const client = wsMocks.FakeChatWsClient.latest
    await act(async () => {
      await client?.replayComplete(0)
    })

    const active = {
      clientUserMessageId: 'stale-active-message',
      query: 'hi',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    }
    const followUp = {
      clientUserMessageId: 'stale-steer-follow-up',
      query: 'Create a goal',
      mentions: [],
      model: 'grok-4.3-latest',
      effort: 'high',
    }
    act(() => {
      result.current.turnQueue.route('session-1', active)
      result.current.turnQueue.route('session-1', followUp)
      result.current.store.startLocalTurn('session-1', {
        requestId: active.clientUserMessageId,
        query: active.query,
        mentions: [],
      })
      result.current.store.ingestCanonical(
        'session-1',
        {
          type: 'turn/started',
          threadId: 'session-1',
          turn: {
            id: 'stale-active-turn',
            items: [],
            itemsView: 'notLoaded',
            error: null,
            status: 'inProgress',
            startedAt: null,
            completedAt: null,
            durationMs: null,
          },
        },
        1
      )
    })
    client?.request.mockRejectedValueOnce(
      new ChatWsRequestError('NO_ACTIVE_TURN', 'no active turn to steer')
    )

    await expect(
      result.current.steerQueuedTurn('session-1', followUp.clientUserMessageId)
    ).resolves.toBe(true)

    const methods = client?.request.mock.calls.map(
      ([request]) => (request as { method: string }).method
    )
    expect(methods?.slice(-2)).toEqual(['turn/steer', 'turn/start'])
    expect(result.current.turnQueue.snapshot('session-1')).toMatchObject({
      activeTurnId: 'turn-1',
      startPending: true,
      pendingSteers: 0,
    })
  })
})


it('restores chat connection and submission after StrictMode effect remount', async () => {
  wsMocks.FakeChatWsClient.latest = null
  wsMocks.FakeChatWsClient.instances = []
  const strictWrapper = ({ children }: { children: ReactNode }) => (
    <StrictMode><QueryClientProvider client={new QueryClient()}>
      <ChatStreamProvider>{children}</ChatStreamProvider>
    </QueryClientProvider></StrictMode>
  )
  const { result } = renderHook(() => useChatStream(), { wrapper: strictWrapper })
  act(() => result.current.connect('strict-session'))
  await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
  await act(async () => { await wsMocks.FakeChatWsClient.latest?.replayComplete(0) })
  await expect(result.current.submitTurn('strict-session', {
    clientUserMessageId: 'strict-send', query: 'hello', mentions: [],
    model: 'grok-4.3-latest', effort: 'high',
  })).resolves.toBe('start')
})
