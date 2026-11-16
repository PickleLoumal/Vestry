import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const captureError = vi.hoisted(() => vi.fn())
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: captureError }))

vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: vi.fn(async () => 'tok'),
}))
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
  onclose: ((event?: Partial<CloseEvent>) => void) | null = null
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
    captureError.mockClear()
    MockSocket.instances = []
    vi.stubGlobal('WebSocket', MockSocket as unknown as typeof WebSocket)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('reports every malformed frame without logging its payload or advancing the cursor', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    socket.onmessage?.({ data: '{PRIVATE_CHAT_PAYLOAD' })
    socket.emit(null)
    socket.emit(['invalid'])
    socket.emit({ method: 'turn/started', params: {} })
    expect(captureError).toHaveBeenCalledTimes(4)
    expect(JSON.stringify(captureError.mock.calls)).not.toContain('PRIVATE_CHAT_PAYLOAD')
    expect(client.getLastSeq()).toBe(0)
    client.close()
  })

  it('reports repeated contract errors without the former development-only dedup gate', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    for (let seq = 1; seq <= 52; seq += 1) {
      socket.emit({
        method: 'vestry/tool/result',
        seq,
        params: { run_id: 'run-1' },
      })
    }
    expect(captureError).toHaveBeenCalledTimes(52)
    expect(captureError).toHaveBeenLastCalledWith(
      expect.any(Error),
      'chat_ws_protocol_invalid',
      expect.objectContaining({
        session_id: 'thread-1',
        run_id: 'run-1',
        seq: 52,
      })
    )
    client.close()
  })

  it('reports a caught RPC rejection and an uncorrelated subscription error', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    const result = client.request({
      id: 'req-1',
      method: 'turn/interrupt',
      params: { threadId: 'thread-1', turnId: 'turn-1' },
    })
    const assertion = expect(result).rejects.toMatchObject({ code: 'FAILED' })
    socket.emit({
      id: 'req-1',
      error: { message: 'Failed to interrupt', data: { code: 'FAILED' } },
    })
    await assertion
    expect(captureError).toHaveBeenLastCalledWith(
      expect.any(Error),
      'chat_ws_request_failed',
      expect.objectContaining({
        request_id: 'req-1',
        method: 'turn/interrupt',
        error_code: 'FAILED',
      })
    )
    socket.emit({
      id: 'subscribe-1',
      error: { message: 'Session unavailable', code: 404 },
    })
    expect(captureError).toHaveBeenCalledTimes(2)
    client.close()
  })

  it.each([1011, 1006])('only deduplicates the documented bootstrap close (%s)', async (code) => {
    vi.useFakeTimers()
    const onBootstrapError = vi.fn()
    const client = new ChatWsClient({ onBootstrapError })
    try {
      const socket = await drive(client)
      const subscribe = socket.sent[0] as { id: string }
      socket.emit({
        id: subscribe.id,
        error: {
          message: 'Chat session bootstrap failed',
          data: { code: 'CHAT_BOOTSTRAP_FAILED', retryable: true },
        },
      })
      // Exercise close arriving before the rejection's Promise callback.
      socket.onclose?.({ code })
      await vi.advanceTimersByTimeAsync(500)
      expect(onBootstrapError).toHaveBeenCalledWith(
        expect.objectContaining({ code: 'CHAT_BOOTSTRAP_FAILED' }), true
      )
      expect(captureError).toHaveBeenCalledTimes(code === 1011 ? 1 : 2)
      expect(captureError.mock.calls[0][1]).toBe('chat_ws_request_failed')
      expect(MockSocket.instances).toHaveLength(2)
      const next = MockSocket.instances[1]
      next.open()
      next.onclose?.({ code: 1011 })
      expect(captureError).toHaveBeenLastCalledWith(
        expect.any(Error), 'chat_ws_disconnected', expect.objectContaining({ close_code: 1011 })
      )
    } finally {
      client.close()
      vi.useRealTimers()
    }
  })

  it('does not deduplicate an uncorrelated bootstrap error and close', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    socket.emit({
      id: 'unknown-request',
      error: { message: 'Chat session bootstrap failed', data: { code: 'CHAT_BOOTSTRAP_FAILED' } },
    })
    socket.onclose?.({ code: 1011 })
    expect(captureError).toHaveBeenCalledTimes(2)
    client.close()
  })

  it('reports unexpected closure once while deliberate closure stays quiet', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    socket.onclose?.({
      code: 1006,
      reason: 'backend stopped',
      wasClean: false,
    })
    expect(captureError).toHaveBeenCalledOnce()
    expect(captureError).toHaveBeenLastCalledWith(
      expect.any(Error),
      'chat_ws_disconnected',
      expect.objectContaining({
        close_code: 1006,
        close_reason: 'backend stopped',
      })
    )
    client.close()
    const other = new ChatWsClient()
    const intentional = await drive(other)
    other.close()
    intentional.onclose?.({ code: 1000, wasClean: true })
    expect(captureError).toHaveBeenCalledOnce()
  })

  it.each(['request', 'send'] as const)(
    'reports a socket write failure once through %s',
    async (path) => {
      const client = new ChatWsClient()
      const socket = await drive(client)
      const error = new Error('Socket buffer unavailable')
      vi.spyOn(socket, 'send').mockImplementation(() => {
        throw error
      })
      const request = {
        id: 'send-failed',
        method: 'turn/interrupt' as const,
        params: { threadId: 'thread-1', turnId: 'turn-1' },
      }
      if (path === 'request')
        await expect(client.request(request)).rejects.toMatchObject({
          code: 'TRANSPORT_SEND_FAILED',
        })
      else expect(() => client.send(request)).toThrow(error)
      expect(captureError).toHaveBeenCalledExactlyOnceWith(error, 'chat_ws_send_failed', {
        session_id: 'thread-1',
        request_id: 'send-failed',
        method: 'turn/interrupt',
      })
      client.close()
    }
  )

  it('reports duplicate request IDs without replacing the first waiter', async () => {
    const client = new ChatWsClient()
    const socket = await drive(client)
    const request = {
      id: 'duplicate',
      method: 'turn/interrupt' as const,
      params: { threadId: 'thread-1', turnId: 'turn-1' },
    }
    const first = client.request(request)
    await expect(client.request(request)).rejects.toMatchObject({ code: 'DUPLICATE_REQUEST_ID' })
    socket.emit({ id: 'duplicate', result: { ok: true } })
    await expect(first).resolves.toEqual({ ok: true })
    expect(captureError).toHaveBeenCalledOnce()
    client.close()
  })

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

  it('accepts provisional and resolved agent item starts', async () => {
    const onCanonicalNotification = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification })
    const socket = await drive(client)

    for (const [index, phase] of [null, 'commentary', 'final_answer'].entries()) {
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

    expect(onCanonicalNotification).toHaveBeenCalledTimes(3)
    expect(onCanonicalNotification.mock.calls.map(([message]) => message.item.phase)).toEqual([
      null,
      'commentary',
      'final_answer',
    ])
  })

  it.each(['completed', 'retracted'])('accepts unresolved completion only for a retraction: %s', async (status) => {
    const onCanonicalNotification = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onCanonicalNotification, onProtocolViolation })
    const socket = await drive(client)
    socket.emit({ method: 'item/completed', seq: 1, params: {
      threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 1,
      item: { type: 'agentMessage', id: 'preview', text: 'Provisional', phase: null, status },
    } })
    expect(onCanonicalNotification).toHaveBeenCalledTimes(status === 'retracted' ? 1 : 0)
    expect(onProtocolViolation).toHaveBeenCalledTimes(status === 'completed' ? 1 : 0)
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
            href: '/agents/sessions/session-1/analysis-artifacts/workspace-1/cell-1/artifact-1',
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
