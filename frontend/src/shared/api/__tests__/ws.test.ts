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
      seq: 1,
      params: {
        error: { message: 'temporary provider failure', code: 'provider_unavailable' },
        willRetry: true,
        threadId: 'thread-1',
        turnId: 'turn-1',
      },
    })

    expect(onCanonicalNotification).toHaveBeenCalledWith(
      {
        type: 'error',
        error: { message: 'temporary provider failure', code: 'provider_unavailable' },
        willRetry: true,
        threadId: 'thread-1',
        turnId: 'turn-1',
      },
      1
    )
  })

  it('accepts non-user items and item-specific deltas through one canonical handler', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'item/started',
      seq: 1,
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 1,
        item: { type: 'reasoning', id: 'reason-1', summary: [], content: [] },
      },
    })
    socket.emit({
      method: 'item/reasoning/textDelta',
      seq: 2,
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

  it.each([
    ['missing', undefined],
    ['null', null],
    ['unknown', 'analysis'],
  ])('rejects an agent item whose phase is %s', async (_label, phase) => {
    const onCanonicalNotification = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification, onProtocolViolation })
    const socket = await drive(client)
    const item: Record<string, unknown> = {
      type: 'agentMessage',
      id: 'answer-1',
      text: '',
    }
    if (phase !== undefined) item.phase = phase

    socket.emit({
      method: 'item/started',
      seq: 1,
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 1,
        item,
      },
    })

    expect(onCanonicalNotification).not.toHaveBeenCalled()
    expect(onProtocolViolation).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'Invalid item/started contract' }),
      'turn-1',
      1
    )
    expect(client.getLastSeq()).toBe(0)
  })

  it('accepts only the two canonical agent phases', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    for (const [index, phase] of ['commentary', 'final_answer'].entries()) {
      socket.emit({
        method: 'item/started',
        seq: index + 1,
        params: {
          threadId: 'thread-1',
          turnId: 'turn-1',
          startedAtMs: index + 1,
          item: {
            type: 'agentMessage',
            id: `assistant-${index}`,
            text: '',
            phase,
          },
        },
      })
    }

    expect(onCanonicalNotification).toHaveBeenCalledTimes(2)
    expect(onCanonicalNotification.mock.calls.map(([message]) => message.item.phase)).toEqual([
      'commentary',
      'final_answer',
    ])
  })

  it('rejects a reasoning summary-part notification without its canonical index', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'item/reasoning/summaryPartAdded',
      seq: 1,
      params: {
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'reason-1',
      },
    })

    expect(onCanonicalNotification).not.toHaveBeenCalled()
  })

  it('rejects a durable notification without its envelope sequence', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    socket.emit({
      method: 'turn/completed',
      params: {
        threadId: 'thread-1',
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

    expect(onCanonicalNotification).not.toHaveBeenCalled()
    expect(client.getLastSeq()).toBe(0)
  })

  it('decodes explicit product sidecars and advances their durable cursor', async () => {
    const onSidecarEnvelope = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope })
    const socket = await drive(client)

    socket.emit({
      method: 'vestry/work/update',
      seq: 7,
      params: {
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

    socket.emit({
      method: 'vestry/tool/result',
      seq: 8,
      params: {
        run_id: 'turn-1',
        sequence: 3,
        call_id: 'call-proposal',
        tool_name: 'propose_account_reconciliation',
        status: 'success',
        outcome: {
          schema_version: 2,
          kind: 'succeeded',
          execution_state: 'completed',
          side_effect_state: 'possible',
          response_action: 'continue',
          error_code: null,
        },
        output: { proposal_group: { group_id: 'grp-reconcile' } },
        artifacts: [],
      },
    })

    expect(client.getLastSeq()).toBe(8)
    expect(onSidecarEnvelope).toHaveBeenNthCalledWith(1, {
      globalSeq: 7,
      event: expect.objectContaining({ event: 'work_update', run_id: 'turn-1' }),
    })
    expect(onSidecarEnvelope).toHaveBeenNthCalledWith(2, {
      globalSeq: 8,
      event: expect.objectContaining({
        event: 'tool_result',
        tool_name: 'propose_account_reconciliation',
      }),
    })
  })

  it('accepts only the v2 artifact envelope on the live stream', async () => {
    const onSidecarEnvelope = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onSidecarEnvelope, onProtocolViolation })
    const socket = await drive(client)

    socket.emit({
      method: 'vestry/artifact/created',
      seq: 1,
      params: {
        run_id: 'turn-1',
        sequence: 1,
        artifact: {
          schema_version: 2,
          artifact_id: 'artifact-1',
          kind: 'image',
          name: 'chart.png',
          mime: 'image/png',
          sha256: 'a'.repeat(64),
          byte_length: 128,
          content: {
            kind: 'stored',
            href:
              '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/artifact-1',
          },
          source_ids: [],
          evidence_ids: [],
          derivation_ids: [],
        },
      },
    })
    socket.emit({
      method: 'vestry/artifact/created',
      seq: 2,
      params: {
        run_id: 'turn-1',
        sequence: 2,
        artifact: {
          artifact_id: 'legacy-artifact',
          kind: 'text',
          mime_type: 'text/plain',
          data: 'legacy',
        },
      },
    })

    expect(onSidecarEnvelope).toHaveBeenCalledTimes(1)
    expect(onSidecarEnvelope).toHaveBeenCalledWith({
      globalSeq: 1,
      event: expect.objectContaining({
        event: 'artifact',
        artifact: expect.objectContaining({ schema_version: 2, artifact_id: 'artifact-1' }),
      }),
    })
    expect(onProtocolViolation).toHaveBeenCalledTimes(1)
    expect(client.getLastSeq()).toBe(1)
  })
})
