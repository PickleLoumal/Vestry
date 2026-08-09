import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: vi.fn(async () => 'tok') }))
vi.mock('../runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => false,
}))

import { ChatWsClient } from '../ws'

class MockSocket {
  static instances: MockSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  static CLOSING = 2
  static CLOSED = 3
  readyState = MockSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  sent: unknown[] = []

  constructor(
    readonly url: string,
    readonly protocols?: string[]
  ) {
    MockSocket.instances.push(this)
  }

  send(data: string): void {
    this.sent.push(JSON.parse(data))
  }
  close(): void {}
  open(): void {
    this.readyState = MockSocket.OPEN
    this.onopen?.()
  }
  emit(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) })
  }
}

const drive = async (client: ChatWsClient): Promise<MockSocket> => {
  await client.connect('thread-1')
  await Promise.resolve()
  await Promise.resolve()
  const socket = MockSocket.instances.at(-1)
  if (!socket) throw new Error('missing socket')
  socket.open()
  return socket
}

describe('ChatWsClient canonical notifications', () => {
  beforeEach(() => {
    MockSocket.instances = []
    vi.stubGlobal('WebSocket', MockSocket as unknown as typeof WebSocket)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('dispatches a notification-only error without treating it as a request response', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'error',
      params: {
        error: { message: 'temporary provider failure', code: 'provider_unavailable' },
        willRetry: true,
        threadId: 'thread-1',
        turnId: 'turn-1',
      },
    })

    expect(onCanonicalNotification).toHaveBeenCalledWith({
      type: 'error',
      error: { message: 'temporary provider failure', code: 'provider_unavailable' },
      willRetry: true,
      threadId: 'thread-1',
      turnId: 'turn-1',
    })
  })

  it('accepts non-user items and item-specific deltas through one canonical handler', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'item/started',
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 1,
        item: { type: 'reasoning', id: 'reason-1', summary: [], content: [] },
      },
    })
    socket.emit({
      method: 'item/reasoning/textDelta',
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'reason-1',
        contentIndex: 0,
        delta: 'Inspecting evidence',
      },
    })

    expect(onCanonicalNotification.mock.calls.map(([message]) => message.type)).toEqual([
      'item/started',
      'item/reasoning/textDelta',
    ])
  })

  it('rejects a reasoning summary-part notification without its canonical index', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'item/reasoning/summaryPartAdded',
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'reason-1',
      },
    })

    expect(onCanonicalNotification).not.toHaveBeenCalled()
  })

  it('decodes explicit product sidecars and advances their durable cursor', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    const socket = await drive(client)

    socket.emit({
      method: 'vestry/work/update',
      params: {
        seq: 7,
        run_id: 'turn-1',
        sequence: 2,
        item_id: 'work-1',
        node: 'analysis',
        provider_turn: 1,
        state: 'working',
        label_key: 'working',
        related_call_ids: [],
      },
    })

    expect(client.getLastSeq()).toBe(7)
    expect(onSidecarEnvelope).toHaveBeenCalledWith({
      globalSeq: 7,
      event: expect.objectContaining({ event: 'work_update', run_id: 'turn-1' }),
    })
  })

})
