import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: vi.fn(async () => 'test-token'),
}))
vi.mock('../runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => false,
}))

import { ChatWsClient } from '../ws'
import literalFrontiers from '@/test/fixtures/literalFrontierEvents.json'

type SentOp = Record<string, unknown>

class FakeWebSocket {
  static instances: FakeWebSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  static CLOSING = 2
  static CLOSED = 3

  url: string
  readyState = FakeWebSocket.CONNECTING
  sent: SentOp[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null

  constructor(url: string, _protocols?: string[]) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }

  send(data: string) {
    this.sent.push(JSON.parse(data) as SentOp)
  }

  close() {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }

  /** Simulate the browser opening the socket. */
  open() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  /** Simulate an inbound server frame. */
  receive(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) })
  }
}

const flush = async () => {
  for (let i = 0; i < 5; i += 1) {
    await Promise.resolve()
  }
}

const lastSocket = () => FakeWebSocket.instances.at(-1)

const subscribeRequests = (socket: FakeWebSocket | undefined): SentOp[] =>
  (socket?.sent ?? []).filter((request) => request.method === 'vestry/subscribe')

const workActivityNotification = (seq: number, params: Record<string, unknown>) => ({
  method: 'vestry/work/activity',
  seq,
  params,
})

const financialMissionProjection = () => ({
  mission: {
    id: 'mission-1',
    user_id: 'user-1',
    ledger_id: 'ledger-1',
    origin_session_id: 's1',
    objective: 'Assess cash safety.',
    status: 'active',
    version: 1,
    acceptance_clauses: [],
    outcome_evaluation_plan: {
      schema_version: 1,
      method: 'all_clauses',
      clause_ids: [],
    },
    active_ledger_revision: 1,
    token_budget: null,
    tokens_used: 0,
    deadline_at: null,
    created_at: '2026-08-28T00:00:00Z',
    updated_at: '2026-08-28T00:00:00Z',
    completed_at: null,
  },
  nodes: [],
  edges: [],
  resources: [],
})

describe('ChatWsClient cursor semantics (b-ws-cursor-merge, VES-168)', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it.each(['result', 'error'] as const)('dispatches interrupt RPC %s while history publication is pending', async (kind) => {
    let finish!: () => void
    const onSessionState = vi.fn()
    const client = new ChatWsClient({
      onReplayComplete: () => new Promise<void>((resolve) => { finish = resolve }),
      onSessionState,
    })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    const request = client.request({ id: 'stop', method: 'turn/interrupt', params: { threadId: 's1', turnId: 'turn-1' } })
    let settled = false
    const observed = request.then(
      () => { settled = true; return 'result' },
      () => { settled = true; return 'error' }
    )
    socket.receive(kind === 'result'
      ? { id: 'stop', result: {} }
      : { id: 'stop', error: { code: -32600, message: 'no active turn to interrupt' } })
    socket.receive({ method: 'vestry/session/state', params: { sessionId: 's1' } })
    await flush()
    expect(settled).toBe(true)
    expect(await observed).toBe(kind)
    expect(onSessionState).not.toHaveBeenCalled()
    finish()
    await flush()
    expect(onSessionState).toHaveBeenCalledOnce()
    client.close()
  })

  it('delivers transient offset deltas without advancing the durable cursor', async () => {
    const onTransientNotification = vi.fn()
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onTransientNotification, onCanonicalNotification })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    socket.receive({ method: 'item/agentMessage/delta', params: { threadId: 's1', turnId: 'turn', itemId: 'answer', delta: 'text', textOffset: 0 } })
    socket.receive({ method: 'item/reasoning/textDelta', params: { threadId: 's1', turnId: 'turn', itemId: 'reasoning', delta: 'thought', contentIndex: 0, textOffset: 0 } })
    socket.receive({ method: 'item/reasoning/summaryTextDelta', params: { threadId: 's1', turnId: 'turn', itemId: 'reasoning', delta: 'summary', summaryIndex: 1, textOffset: 0 } })
    expect(onTransientNotification).toHaveBeenCalledTimes(3)
    expect(onTransientNotification).toHaveBeenLastCalledWith(expect.objectContaining({
      type: 'item/reasoning/summaryTextDelta', summaryIndex: 1, textOffset: 0,
    }))
    expect(onCanonicalNotification).not.toHaveBeenCalled()
    expect(client.getLastSeq()).toBe(10)
    socket.receive({ method: 'item/agentMessage/delta', seq: 11, params: { threadId: 's1', turnId: 'turn', itemId: 'answer', delta: 'old durable history', textOffset: 4 } })
    expect(onCanonicalNotification).toHaveBeenCalledOnce()
    expect(onCanonicalNotification).toHaveBeenLastCalledWith(expect.objectContaining({ textOffset: 4 }), 11)
    expect(client.getLastSeq()).toBe(11)
    client.close()
  })

  it('decodes older history through the canonical boundary without live lifecycle callbacks', () => {
    const frames = ChatWsClient.parseHistoryNotifications([
      { method: 'item/started', seq: 1, params: { threadId: 's1', turnId: 'turn', startedAtMs: 1, item: { type: 'userMessage', id: 'user', clientId: null, content: [{ type: 'text', text: 'past question' }] } } },
      { method: 'item/agentMessage/delta', seq: 2, params: { threadId: 's1', turnId: 'turn', itemId: 'answer', delta: 'past answer' } },
    ])
    expect(frames).toHaveLength(2)
    expect(frames[0]).toMatchObject({ kind: 'canonical', globalSeq: 1, notification: { type: 'item/started' } })
    expect(() => ChatWsClient.parseHistoryNotifications([{ method: 'item/started', seq: 1, params: {} }])).toThrow()
  })

  it('passes cold history pagination metadata and leaves warm replay metadata absent', async () => {
    const onReplayComplete = vi.fn()
    const client = new ChatWsClient({ onReplayComplete })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 100, beforeSequence: 25, hasMore: true } })
    expect(onReplayComplete).toHaveBeenLastCalledWith(100, { beforeSequence: 25, hasMore: true }, expect.any(Function))
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 105 } })
    expect(onReplayComplete).toHaveBeenLastCalledWith(105, undefined, expect.any(Function))
    client.close()
  })

  it('orders live notifications behind asynchronous history publication', async () => {
    let finish!: () => void
    const onSessionState = vi.fn()
    const client = new ChatWsClient({
      onReplayComplete: () =>
        new Promise<void>((resolve) => {
          finish = resolve
        }),
      onSessionState,
    })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    socket.receive({ method: 'vestry/session/state', params: { sessionId: 's1' } })
    expect(onSessionState).not.toHaveBeenCalled()
    finish()
    await flush()
    expect(onSessionState).toHaveBeenCalledTimes(1)
    client.close()
  })

  it('yields to input while draining a live backlog after replay', async () => {
    vi.useFakeTimers()
    let finish!: () => void
    const onSessionState = vi.fn()
    const client = new ChatWsClient({
      onReplayComplete: () =>
        new Promise<void>((resolve) => {
          finish = resolve
        }),
      onSessionState,
    })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    for (let index = 0; index < 1000; index++) {
      socket.receive({ method: 'vestry/session/state', params: { sessionId: 's1' } })
    }
    let atInput = -1
    setTimeout(() => {
      atInput = onSessionState.mock.calls.length
    }, 0)
    finish()
    await vi.runAllTimersAsync()
    expect(atInput).toBeGreaterThanOrEqual(0)
    expect(atInput).toBeLessThanOrEqual(200)
    expect(onSessionState).toHaveBeenCalledTimes(1000)
    client.close()
  })

  it('drops old-socket frames queued behind an invalidated replay', async () => {
    let finish!: () => void
    const onSessionState = vi.fn()
    const client = new ChatWsClient({
      onReplayComplete: () =>
        new Promise<void>((resolve) => {
          finish = resolve
        }),
      onSessionState,
    })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    socket.receive({ method: 'vestry/session/state', params: { sessionId: 's1' } })
    client.close()
    finish()
    await flush()
    expect(onSessionState).not.toHaveBeenCalled()
  })

  it('fails a rejected history publication and resets its uncommitted cursor', async () => {
    const onBootstrapError = vi.fn()
    const error = new Error('projection failed')
    const client = new ChatWsClient({
      onReplayComplete: async () => {
        throw error
      },
      onBootstrapError,
    })
    await client.connect('s1')
    lastSocket()!.open()
    lastSocket()!.receive({ method: 'vestry/replay/completed', params: { seq: 10 } })
    await flush()
    expect(onBootstrapError).toHaveBeenCalledWith(error)
    expect(client.getLastSeq()).toBe(0)
    expect(client.getStatus()).toBe('closed')
  })

  it('reports permanent bootstrap failure and stops reconnecting until explicit retry', async () => {
    vi.useFakeTimers()
    const onBootstrapError = vi.fn()
    const client = new ChatWsClient({ onBootstrapError })
    await client.connect('s1')
    const socket = lastSocket()!
    socket.open()
    socket.receive({
      id: subscribeRequests(socket)[0].id,
      error: {
        code: -32603,
        message: 'Chat session bootstrap failed',
        data: { code: 'CHAT_BOOTSTRAP_FAILED', retryable: false },
      },
    })
    await flush()
    expect(onBootstrapError).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'CHAT_BOOTSTRAP_FAILED' })
    )
    expect(client.getStatus()).toBe('closed')
    await vi.advanceTimersByTimeAsync(10_000)
    expect(FakeWebSocket.instances).toHaveLength(1)
    await client.connect('s1')
    expect(FakeWebSocket.instances).toHaveLength(2)
    client.close()
  })

  it('keeps backoff across sockets that open but fail bootstrap', async () => {
    vi.useFakeTimers()
    const client = new ChatWsClient()
    const fail = async () => {
      const socket = lastSocket()!
      socket.open()
      socket.receive({
        id: subscribeRequests(socket)[0].id,
        error: {
          code: -32603,
          message: 'Chat session bootstrap failed',
          data: { code: 'CHAT_BOOTSTRAP_FAILED', retryable: true },
        },
      })
      await flush()
      socket.close()
      await flush()
    }
    await client.connect('s1')
    await fail()
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeWebSocket.instances).toHaveLength(2)
    await fail()
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeWebSocket.instances).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeWebSocket.instances).toHaveLength(3)
    const socket = lastSocket()!
    socket.open()
    socket.receive({ id: subscribeRequests(socket)[0].id, result: {} })
    await flush()
    socket.close()
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeWebSocket.instances).toHaveLength(4)
    client.close()
  })

  it('recovers temporary subscription write failures silently', async () => {
    vi.useFakeTimers()
    const error = new Error('Socket buffer unavailable')
    const onBootstrapError = vi.fn()
    const client = new ChatWsClient({ onBootstrapError })
    await client.connect('s1')
    const socket = lastSocket()!
    vi.spyOn(socket, 'send').mockImplementation(() => { throw error })
    socket.open()
    await flush()
    expect(onBootstrapError).not.toHaveBeenCalled()
    expect(client.getStatus()).toBe('closed')
    await vi.advanceTimersByTimeAsync(500)
    expect(FakeWebSocket.instances).toHaveLength(2)
    client.close()
  })

  it('subscribes with after_seq=0 on a first cold connect', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    expect(subscribeRequests(lastSocket())[0]).toMatchObject({
      method: 'vestry/subscribe',
      params: { sessionId: 's1', afterSeq: 0 },
    })
  })

  it('flushes critical turn requests ahead of ordinary reconnect work', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    void client
      .request({
        id: 'permission-1',
        method: 'vestry/toolPermission/resolve',
        params: { callId: 'call-1', approved: true },
      })
      .catch(() => undefined)
    void client
      .request({
        id: 'steer-1',
        method: 'turn/steer',
        params: {
          threadId: 's1',
          expectedTurnId: 'turn-1',
          clientUserMessageId: 'message-1',
          input: [{ type: 'text', text: 'change direction' }],
        },
      })
      .catch(() => undefined)

    lastSocket()?.open()

    expect(lastSocket()?.sent.map((request) => request.method)).toEqual([
      'vestry/subscribe',
      'turn/steer',
      'vestry/toolPermission/resolve',
    ])
    client.close()
  })

  it('resumes a warm session from its remembered cursor', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    // Advance the cursor via inbound events.
    lastSocket()?.receive(
      workActivityNotification(7, {
        run_id: 'r',
        sequence: 0,
        item_id: 'r:preparing',
        activity_key: 'preparing',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      })
    )

    // Switch away and back → should resume from seq 7, not replay in full.
    await client.connect('s2', 0)
    await flush()
    lastSocket()?.open()
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    const requests = subscribeRequests(lastSocket())
    expect(requests.at(-1)).toMatchObject({ params: { sessionId: 's1', afterSeq: 7 } })
  })

  it('resetSessionSeq forces a full replay (after_seq=0) on the next connect', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()
    lastSocket()?.receive(
      workActivityNotification(12, {
        run_id: 'r',
        sequence: 0,
        item_id: 'r:preparing',
        activity_key: 'preparing',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      })
    )

    await client.connect('s2', 0)
    await flush()
    lastSocket()?.open()

    // Forget the cursor (LRU eviction in the store), then revisit s1.
    client.resetSessionSeq('s1')
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    expect(subscribeRequests(lastSocket()).at(-1)).toMatchObject({
      params: { sessionId: 's1', afterSeq: 0 },
    })
  })

  it('routes the canonical replay_complete cursor to the handler', async () => {
    const onReplayComplete = vi.fn()
    const client = new ChatWsClient({ onReplayComplete })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({ method: 'vestry/replay/completed', params: { seq: 9 } })
    expect(onReplayComplete).toHaveBeenCalledWith(9, undefined, expect.any(Function))
  })

  it('routes a Mission Board update through the ordinary sequenced sidecar stream', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({
      method: 'vestry/financialMission/updated',
      seq: 11,
      params: {
        run_id: 'turn-1',
        sequence: 4,
        cause_call_id: 'call-mission-1',
        mission: financialMissionProjection(),
      },
    })

    expect(onSidecarEnvelope).toHaveBeenCalledWith({
      globalSeq: 11,
      event: expect.objectContaining({
        event: 'financial_mission_updated',
        mission: expect.objectContaining({ mission: expect.objectContaining({ id: 'mission-1' }) }),
      }),
    })
    expect(client.getLastSeq()).toBe(11)
  })

  it('keeps the historical tip separate from the authoritative active turn', async () => {
    const onSessionState = vi.fn()
    const client = new ChatWsClient({ onSessionState })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({
      method: 'vestry/session/state',
      params: {
        sessionId: 's1',
        activeTipTurnId: 'turn-completed',
        activeTurnId: null,
        feedbackVotes: {},
        interactions: [],
      },
    })

    expect(onSessionState).toHaveBeenCalledWith(
      expect.objectContaining({
        active_tip_turn_id: 'turn-completed',
        active_turn_id: null,
      })
    )
  })

  it('delivers runtime events as envelopes carrying the global_seq cursor', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive(
      workActivityNotification(3, {
        run_id: 'r',
        sequence: 0,
        item_id: 'r:starting-analysis',
        activity_key: 'starting_analysis',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      })
    )
    expect(onSidecarEnvelope).toHaveBeenCalledWith(
      expect.objectContaining({
        globalSeq: 3,
        event: expect.objectContaining({ event: 'work_activity' }),
      })
    )
  })

  it('decodes evidence frontier sidecars idempotently across replay and live', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    const notification = {
      method: 'vestry/evidence/frontierUpdated',
      seq: 5,
      params: {
        run_id: 'r',
        sequence: 2,
        frontier_version: 2,
        frontier_size: 4,
        cause_call_id: 'call-balance',
        added: [],
        proof_status: 'pending',
        proof_attempts: 0,
      },
    }
    lastSocket()?.receive(notification)
    lastSocket()?.receive(notification)

    expect(onSidecarEnvelope).toHaveBeenCalledTimes(1)
    expect(onSidecarEnvelope).toHaveBeenCalledWith({
      globalSeq: 5,
      event: expect.objectContaining({
        event: 'evidence_frontier_updated',
        frontier_version: 2,
        proof_status: 'pending',
      }),
    })
    expect(client.getLastSeq()).toBe(5)
  })

  it.each(literalFrontiers)('preserves exact source text "$source" in live and replayed frontiers', async ({ source, event }) => {
    // This fixture is produced and validated by the Python evidence contract.
    // A new connection must also accept an already-persisted frontier.
    for (const session of ['live', 'replay']) {
      const onSidecarEnvelope = vi.fn()
      const onProtocolViolation = vi.fn()
      const client = new ChatWsClient({ onSidecarEnvelope, onProtocolViolation })
      await client.connect(session, 0)
      await flush()
      lastSocket()?.open()
      const { event: _eventName, ...params } = event
      const notification = { method: 'vestry/evidence/frontierUpdated', seq: 5, params }
      lastSocket()?.receive(notification)
      lastSocket()?.receive(notification)

      expect(onProtocolViolation).not.toHaveBeenCalled()
      expect(onSidecarEnvelope).toHaveBeenCalledTimes(1)
      const added = onSidecarEnvelope.mock.calls[0][0].event.added[0]
      expect(added.handle.display_value).toBe(source)
      expect(added.item.display_value).toBe(source)
      expect(added.item.presentation.value).toBe(source)
      expect(added.item.literal.lexical_value).toBe(source)
      expect(client.getLastSeq()).toBe(5)
      client.close()
    }
  })

  it('delivers typed native web-search activity details without flattening them', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive(
      workActivityNotification(4, {
        run_id: 'r',
        sequence: 1,
        item_id: 'search-1',
        activity_key: 'web_search',
        status: 'completed',
        duration_ms: 28,
        metadata: {},
        details: {
          schema_version: 2,
          action: 'search',
          query: 'latest market outlook',
          queries: ['latest market outlook', 'Hang Seng outlook'],
          url: null,
          pattern: null,
          sources: [
            {
              url: 'https://example.com/markets',
              title: 'Market outlook',
              published_at: null,
              source: null,
            },
            { url: 'https://example.net/hsi' },
          ],
          error: null,
        },
        source: 'orchestrator',
      })
    )

    expect(onSidecarEnvelope).toHaveBeenCalledWith({
      globalSeq: 4,
      event: expect.objectContaining({
        event: 'work_activity',
        activity_key: 'web_search',
        details: {
          schema_version: 2,
          action: 'search',
          query: 'latest market outlook',
          queries: ['latest market outlook', 'Hang Seng outlook'],
          url: null,
          pattern: null,
          sources: [
            {
              url: 'https://example.com/markets',
              title: 'Market outlook',
              published_at: null,
              source: null,
            },
            { url: 'https://example.net/hsi', title: null, published_at: null, source: null },
          ],
          error: null,
        },
      }),
    })
    expect(client.getLastSeq()).toBe(4)
  })

  it('rejects a web-search activity that omits its typed details', async () => {
    const onSidecarEnvelope = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onProtocolViolation, onSidecarEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive(
      workActivityNotification(5, {
        run_id: 'r',
        sequence: 1,
        item_id: 'search-invalid',
        activity_key: 'web_search',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      })
    )

    expect(onSidecarEnvelope).not.toHaveBeenCalled()
    expect(onProtocolViolation).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'ZodError', issues: expect.any(Array) }),
      'r',
      5
    )
    expect(client.getLastSeq()).toBe(0)
  })

  it('advances the same cursor from a canonical terminal notification', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({
      method: 'turn/completed',
      seq: 3196,
      params: {
        threadId: 's1',
        turn: {
          id: 'turn-1',
          items: [],
          itemsView: 'full',
          error: null,
          status: 'completed',
          startedAt: 1,
          completedAt: 2,
          durationMs: 1,
        },
      },
    })

    expect(client.getLastSeq()).toBe(3196)
    expect(onCanonicalNotification).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'turn/completed' }),
      3196
    )
  })

  it('accepts context compaction through the canonical item protocol', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({
      method: 'item/started',
      seq: 4,
      params: {
        threadId: 's1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'contextCompaction',
          id: 'context-compaction:turn-1:cw_1',
          source: 'automatic',
          status: 'inProgress',
          durationMs: null,
        },
      },
    })

    expect(onCanonicalNotification).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'item/started',
        item: expect.objectContaining({ type: 'contextCompaction' }),
      }),
      4
    )
    expect(client.getLastSeq()).toBe(4)
  })
})
