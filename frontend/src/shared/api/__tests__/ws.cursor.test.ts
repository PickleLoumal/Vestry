import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: vi.fn(async () => 'test-token'),
}))
vi.mock('../runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => false,
}))

import { ChatWsClient } from '../ws'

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

describe('ChatWsClient cursor semantics (b-ws-cursor-merge, VES-168)', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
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
    expect(onReplayComplete).toHaveBeenCalledWith(9)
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
})
