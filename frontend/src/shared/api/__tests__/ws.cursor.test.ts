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

const subscribeOps = (socket: FakeWebSocket | undefined): SentOp[] =>
  (socket?.sent ?? []).filter((op) => op.op === 'subscribe')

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

    expect(subscribeOps(lastSocket())[0]).toMatchObject({
      op: 'subscribe',
      session_id: 's1',
      after_seq: 0,
    })
  })

  it('resumes a warm session from its remembered cursor', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    // Advance the cursor via inbound events.
    lastSocket()?.receive({
      type: 'event',
      seq: 7,
      data: {
        event: 'work_activity',
        run_id: 'r',
        sequence: 0,
        item_id: 'r:preparing',
        activity_key: 'preparing',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      },
    })

    // Switch away and back → should resume from seq 7, not replay in full.
    await client.connect('s2', 0)
    await flush()
    lastSocket()?.open()
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    const ops = subscribeOps(lastSocket())
    expect(ops.at(-1)).toMatchObject({ session_id: 's1', after_seq: 7 })
  })

  it('resetSessionSeq forces a full replay (after_seq=0) on the next connect', async () => {
    const client = new ChatWsClient({})
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()
    lastSocket()?.receive({
      type: 'event',
      seq: 12,
      data: {
        event: 'work_activity',
        run_id: 'r',
        sequence: 0,
        item_id: 'r:preparing',
        activity_key: 'preparing',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      },
    })

    await client.connect('s2', 0)
    await flush()
    lastSocket()?.open()

    // Forget the cursor (LRU eviction in the store), then revisit s1.
    client.resetSessionSeq('s1')
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    expect(subscribeOps(lastSocket()).at(-1)).toMatchObject({ session_id: 's1', after_seq: 0 })
  })

  it('routes replay_complete with transcript_source to the handler', async () => {
    const onReplayComplete = vi.fn()
    const client = new ChatWsClient({ onReplayComplete })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({ type: 'replay_complete', seq: 9, transcript_source: 'legacy' })
    expect(onReplayComplete).toHaveBeenCalledWith(9, 'legacy')
  })

  it('delivers runtime events as envelopes carrying the global_seq cursor', async () => {
    const onEnvelope = vi.fn()
    const client = new ChatWsClient({ onEnvelope })
    await client.connect('s1', 0)
    await flush()
    lastSocket()?.open()

    lastSocket()?.receive({
      type: 'event',
      seq: 3,
      data: {
        event: 'work_activity',
        run_id: 'r',
        sequence: 0,
        item_id: 'r:starting-analysis',
        activity_key: 'starting_analysis',
        status: 'started',
        metadata: {},
        source: 'orchestrator',
      },
    })
    expect(onEnvelope).toHaveBeenCalledWith(
      expect.objectContaining({
        globalSeq: 3,
        event: expect.objectContaining({ event: 'work_activity' }),
      })
    )
  })
})
