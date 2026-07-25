import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let localAppMode = false

// Mock the async token fetch + base-url resolution so `connect()` is hermetic.
// ws.ts imports `getApiBaseUrl` from `./runtime`, so the mock target below
// resolves to the same module (`src/shared/api/runtime`).
vi.mock('@/lib/supabaseClient', () => ({
  getSupabaseAccessToken: vi.fn(async () => 'tok'),
}))
vi.mock('../runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => localAppMode,
}))

import { ChatWsClient } from '../ws'

type SentOp = Record<string, unknown>

/**
 * Minimal WebSocket double. The production code references the static
 * `WebSocket.OPEN` / `WebSocket.CONNECTING` constants in `open()`, so the stub
 * must expose them. Sent frames are stored parsed for ergonomic assertions.
 */
class MockSocket {
  static instances: MockSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  static CLOSING = 2
  static CLOSED = 3

  url: string
  protocols?: string[]
  readyState = MockSocket.CONNECTING
  sent: SentOp[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null

  constructor(url: string, protocols?: string[]) {
    this.url = url
    this.protocols = protocols
    MockSocket.instances.push(this)
  }

  send(data: string): void {
    this.sent.push(JSON.parse(data) as SentOp)
  }

  close(): void {
    this.readyState = MockSocket.CLOSED
    this.onclose?.()
  }

  /** Simulate the browser transitioning the socket to OPEN. */
  open(): void {
    this.readyState = MockSocket.OPEN
    this.onopen?.()
  }

  /** Simulate an inbound server frame (stringified on the wire). */
  emit(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) })
  }
}

/** `connect()` awaits the token fetch; drain the microtask queue before opening. */
const flushMicrotasks = async (): Promise<void> => {
  for (let i = 0; i < 5; i += 1) {
    await Promise.resolve()
  }
}

const lastSocket = (): MockSocket | undefined => MockSocket.instances.at(-1)

const subscribeOps = (socket: MockSocket | undefined): SentOp[] =>
  (socket?.sent ?? []).filter((op) => op.op === 'subscribe')

const lastSubscribe = (socket: MockSocket | undefined): SentOp | undefined =>
  subscribeOps(socket).at(-1)

/** Drive a connect → microtask flush → socket open and return the live socket. */
const drive = async (
  client: ChatWsClient,
  sessionId: string,
  afterSeq?: number
): Promise<MockSocket> => {
  await client.connect(sessionId, afterSeq)
  await flushMicrotasks()
  const socket = lastSocket()
  if (!socket) {
    throw new Error('no socket created')
  }
  socket.open()
  return socket
}

/** Minimal payload that passes `RuntimeStreamEventSchema.safeParse` for run_started. */
const runStartedEvent = (overrides: Record<string, unknown> = {}): Record<string, unknown> => ({
  event: 'run_started',
  run_id: 'run-1',
  sequence: 0,
  input: 'How is my runway?',
  ...overrides,
})

describe('ChatWsClient (ws.ts) cursor + replay semantics (VES-168)', () => {
  beforeEach(() => {
    MockSocket.instances = []
    localAppMode = false
    vi.stubGlobal('WebSocket', MockSocket as unknown as typeof WebSocket)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('first connect subscribes with after_seq from the caller (cold connect honors afterSeq)', async () => {
    // Default afterSeq (0) on a cold connect.
    const client = new ChatWsClient({})
    const socket = await drive(client, 's1')
    expect(socket.protocols).toEqual(['vestry.v1'])
    expect(lastSubscribe(socket)).toMatchObject({
      op: 'subscribe',
      session_id: 's1',
      after_seq: 0,
      access_token: 'tok',
      capabilities: ['work_activity'],
    })

    // A non-zero afterSeq is honored only on the very first (cold) connect,
    // because previousSessionId === null. This documents the resume contract.
    const resumed = new ChatWsClient({})
    const resumedSocket = await drive(resumed, 's9', 3)
    expect(lastSubscribe(resumedSocket)).toMatchObject({
      op: 'subscribe',
      session_id: 's9',
      after_seq: 3,
      capabilities: ['work_activity'],
    })
  })

  it('does not send Supabase access_token in local-app mode', async () => {
    localAppMode = true
    const client = new ChatWsClient({})
    const socket = await drive(client, 's-local')

    expect(lastSubscribe(socket)).toMatchObject({
      op: 'subscribe',
      session_id: 's-local',
      after_seq: 0,
      capabilities: ['work_activity'],
    })
    expect(lastSubscribe(socket)).not.toHaveProperty('access_token')
  })

  it('advances the cursor on inbound events and fires onEnvelope with the global_seq', async () => {
    const onEnvelope = vi.fn()
    const client = new ChatWsClient({ onEnvelope })
    const socket = await drive(client, 's1')

    socket.emit({ type: 'event', seq: 5, data: runStartedEvent() })

    expect(client.getLastSeq()).toBe(5)
    expect(onEnvelope).toHaveBeenCalledTimes(1)
    expect(onEnvelope).toHaveBeenCalledWith(
      expect.objectContaining({
        globalSeq: 5,
        event: expect.objectContaining({ event: 'run_started' }),
      })
    )
  })

  it('normalizes the removed run_started.graph field only at the replay boundary', async () => {
    const onEnvelope = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onProtocolViolation })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'event',
      seq: 5,
      data: runStartedEvent({ graph: 'removed-runtime-identity' }),
    })

    expect(client.getLastSeq()).toBe(5)
    expect(onProtocolViolation).not.toHaveBeenCalled()
    expect(onEnvelope).toHaveBeenCalledWith({
      globalSeq: 5,
      event: expect.not.objectContaining({ graph: expect.anything() }),
    })
  })

  it('dispatches live answer previews without advancing the replay cursor', async () => {
    const onEnvelope = vi.fn()
    const onTransientEvent = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onTransientEvent })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'transient_event',
      data: {
        event: 'answer_preview_delta',
        run_id: 'run-1',
        sequence: 1,
        node: 'synthesis',
        delta: 'Hello',
      },
    })

    expect(client.getLastSeq()).toBe(0)
    expect(onEnvelope).not.toHaveBeenCalled()
    expect(onTransientEvent).toHaveBeenCalledWith(
      expect.objectContaining({ event: 'answer_preview_delta', delta: 'Hello' })
    )
  })

  it('surfaces invalid runtime contracts as protocol violations without consuming the cursor', async () => {
    const onEnvelope = vi.fn()
    const onProtocolViolation = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onProtocolViolation })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'event',
      seq: 7,
      data: { event: 'run_started', run_id: 'run-corrupt', sequence: 0 },
    })

    expect(client.getLastSeq()).toBe(0)
    expect(onEnvelope).not.toHaveBeenCalled()
    expect(onProtocolViolation).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'ProtocolViolation' }),
      'run-corrupt',
      7
    )
  })

  it('keeps v2 tool semantic metadata intact across the websocket validation boundary', async () => {
    const onEnvelope = vi.fn()
    const onToolCall = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onToolCall })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'event',
      seq: 6,
      data: {
        event: 'tool_call',
        run_id: 'run-1',
        sequence: 1,
        node: 'tool_execution',
        call_id: 'call-read-1',
        tool_name: 'ledger_recent_spending_read',
        arguments: {},
        display: {
          schema_version: 2,
          user_facing_name: 'Ledger recent spending',
          group: 'ledger',
          capability_kind: 'read',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
          collapse_kind: 'read',
          result_kind: 'text',
          state: 'running',
        },
      },
    })

    const expectedDisplay = expect.objectContaining({
      schema_version: 2,
      capability_kind: 'read',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
    })
    expect(onToolCall).toHaveBeenCalledWith(expect.objectContaining({ display: expectedDisplay }))
    expect(onEnvelope).toHaveBeenCalledWith(
      expect.objectContaining({
        globalSeq: 6,
        event: expect.objectContaining({ display: expectedDisplay }),
      })
    )
  })

  it('validates and dispatches all assistant commentary lifecycle events', async () => {
    const onAssistantMessageStarted = vi.fn()
    const onAssistantMessageDelta = vi.fn()
    const onAssistantMessage = vi.fn()
    const client = new ChatWsClient({
      onAssistantMessageStarted,
      onAssistantMessageDelta,
      onAssistantMessage,
    })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'event',
      seq: 1,
      data: {
        event: 'assistant_message_started',
        run_id: 'run-1',
        sequence: 1,
        item_id: 'message-1',
        phase: 'commentary',
        output_index: 0,
      },
    })
    socket.emit({
      type: 'event',
      seq: 2,
      data: {
        event: 'assistant_message_delta',
        run_id: 'run-1',
        sequence: 2,
        item_id: 'message-1',
        phase: 'commentary',
        output_index: 0,
        delta: ' \n',
      },
    })
    socket.emit({
      type: 'event',
      seq: 3,
      data: {
        event: 'assistant_message',
        run_id: 'run-1',
        sequence: 3,
        item_id: 'message-1',
        phase: 'commentary',
        output_index: 0,
        text: 'I’ll inspect the ledger first.',
      },
    })

    expect(onAssistantMessageStarted).toHaveBeenCalledWith(
      expect.objectContaining({ item_id: 'message-1', output_index: 0 })
    )
    expect(onAssistantMessageDelta).toHaveBeenCalledWith(
      expect.objectContaining({ item_id: 'message-1', delta: ' \n' })
    )
    expect(onAssistantMessage).toHaveBeenCalledWith(
      expect.objectContaining({ item_id: 'message-1', text: 'I’ll inspect the ledger first.' })
    )
    expect(client.getLastSeq()).toBe(3)
  })

  it('does not advance the cursor for an invalid event and accepts a valid retry at the same seq', async () => {
    const onEnvelope = vi.fn()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const client = new ChatWsClient({ onEnvelope })
    const socket = await drive(client, 's1')

    socket.emit({
      type: 'event',
      seq: 5,
      data: {
        event: 'assistant_message',
        run_id: 'run-1',
        sequence: 1,
        item_id: 'message-1',
        phase: 'commentary',
      },
    })
    expect(client.getLastSeq()).toBe(0)
    expect(onEnvelope).not.toHaveBeenCalled()

    socket.emit({ type: 'event', seq: 5, data: runStartedEvent() })
    expect(client.getLastSeq()).toBe(5)
    expect(onEnvelope).toHaveBeenCalledTimes(1)

    warn.mockRestore()
  })

  it('logs each invalid contract shape once without retaining the raw event object', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const client = new ChatWsClient({})
    const socket = await drive(client, 's1')
    const invalid = {
      event: 'assistant_message',
      run_id: 'run-1',
      sequence: 1,
      item_id: 'message-1',
      phase: 'commentary',
    }

    socket.emit({ type: 'event', seq: 5, data: invalid })
    socket.emit({ type: 'event', seq: 6, data: invalid })

    expect(warn).toHaveBeenCalledTimes(1)
    expect(warn).toHaveBeenCalledWith(
      expect.stringContaining('assistant_message validation failed')
    )
    expect(warn.mock.calls[0]).toHaveLength(1)
    warn.mockRestore()
  })

  it('dedups events at or below the cursor and only dispatches strictly-greater seqs', async () => {
    const onEnvelope = vi.fn()
    const onRunStarted = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onRunStarted })
    const socket = await drive(client, 's1')

    // Establish the cursor at 5.
    socket.emit({ type: 'event', seq: 5, data: runStartedEvent() })
    expect(client.getLastSeq()).toBe(5)
    expect(onEnvelope).toHaveBeenCalledTimes(1)
    expect(onRunStarted).toHaveBeenCalledTimes(1)

    // seq == lastSeq → dedup (no dispatch).
    socket.emit({ type: 'event', seq: 5, data: runStartedEvent() })
    // seq < lastSeq → dedup (no dispatch).
    socket.emit({ type: 'event', seq: 3, data: runStartedEvent() })
    expect(client.getLastSeq()).toBe(5)
    expect(onEnvelope).toHaveBeenCalledTimes(1)
    expect(onRunStarted).toHaveBeenCalledTimes(1)

    // seq > lastSeq → dispatch + advance.
    socket.emit({ type: 'event', seq: 6, data: runStartedEvent() })
    expect(client.getLastSeq()).toBe(6)
    expect(onEnvelope).toHaveBeenCalledTimes(2)
    expect(onRunStarted).toHaveBeenCalledTimes(2)
  })

  it('fires onEnvelope before onEvent and the per-type handler, carrying {globalSeq, event}', async () => {
    const onEnvelope = vi.fn()
    const onEvent = vi.fn()
    const onRunStarted = vi.fn()
    const client = new ChatWsClient({ onEnvelope, onEvent, onRunStarted })
    const socket = await drive(client, 's1')

    socket.emit({ type: 'event', seq: 1, data: runStartedEvent({ input: 'ordering check' }) })

    // Dispatch order is onEnvelope → onEvent → on<Type>.
    const envelopeOrder = onEnvelope.mock.invocationCallOrder[0]
    const eventOrder = onEvent.mock.invocationCallOrder[0]
    const runStartedOrder = onRunStarted.mock.invocationCallOrder[0]
    expect(envelopeOrder).toBeLessThan(eventOrder)
    expect(eventOrder).toBeLessThan(runStartedOrder)

    expect(onEnvelope).toHaveBeenCalledWith({
      globalSeq: 1,
      event: expect.objectContaining({ event: 'run_started', input: 'ordering check' }),
    })
  })

  it('routes replay_complete and normalizes transcript_source (legacy/events pass through, else undefined)', async () => {
    const legacy = vi.fn()
    const legacyClient = new ChatWsClient({ onReplayComplete: legacy })
    const legacySocket = await drive(legacyClient, 's1')
    legacySocket.emit({ type: 'replay_complete', seq: 10, transcript_source: 'legacy' })
    expect(legacy).toHaveBeenCalledWith(10, 'legacy')

    const events = vi.fn()
    const eventsClient = new ChatWsClient({ onReplayComplete: events })
    const eventsSocket = await drive(eventsClient, 's2')
    eventsSocket.emit({ type: 'replay_complete', seq: 4, transcript_source: 'events' })
    expect(events).toHaveBeenCalledWith(4, 'events')

    // Unknown transcript_source → undefined.
    const unknown = vi.fn()
    const unknownClient = new ChatWsClient({ onReplayComplete: unknown })
    const unknownSocket = await drive(unknownClient, 's3')
    unknownSocket.emit({ type: 'replay_complete', seq: 6, transcript_source: 'garbage' })
    expect(unknown).toHaveBeenCalledWith(6, undefined)

    // Absent transcript_source → undefined.
    const absent = vi.fn()
    const absentClient = new ChatWsClient({ onReplayComplete: absent })
    const absentSocket = await drive(absentClient, 's4')
    absentSocket.emit({ type: 'replay_complete', seq: 7 })
    expect(absent).toHaveBeenCalledWith(7, undefined)
  })

  it('routes the session_state sidecar frame to onSessionState with the full message', async () => {
    const onSessionState = vi.fn()
    const client = new ChatWsClient({ onSessionState })
    const socket = await drive(client, 's1')

    const sessionState = {
      type: 'session_state',
      session_id: 's1',
      active_tip_interaction_id: 'run-1',
      feedback_votes: { 'run-1': 1 },
      interactions: [{ interaction_id: 'run-1', proposal_groups: [], approvals: [] }],
    }
    socket.emit(sessionState)

    expect(onSessionState).toHaveBeenCalledTimes(1)
    expect(onSessionState).toHaveBeenCalledWith(
      expect.objectContaining({
        session_id: 's1',
        active_tip_interaction_id: 'run-1',
        feedback_votes: { 'run-1': 1 },
        interactions: [{ interaction_id: 'run-1', proposal_groups: [], approvals: [] }],
      })
    )
  })

  it('remembers a per-session cursor across switches and resetSessionSeq forces full replay', async () => {
    const client = new ChatWsClient({})

    // s1 → advance cursor to 5.
    const s1 = await drive(client, 's1')
    s1.emit({ type: 'event', seq: 5, data: runStartedEvent() })
    expect(client.getLastSeq()).toBe(5)

    // Switch away to s2 (full replay for the unseen session) ...
    const s2 = await drive(client, 's2')
    expect(lastSubscribe(s2)).toMatchObject({ session_id: 's2', after_seq: 0 })

    // ... and back to s1 → resumes from the remembered cursor (5), not 0.
    const s1Again = await drive(client, 's1')
    expect(lastSubscribe(s1Again)).toMatchObject({ session_id: 's1', after_seq: 5 })

    // resetSessionSeq forgets the cursor; the next (re)connection replays in full.
    // A session switch is required to observe a fresh subscribe op, since a
    // same-session connect short-circuits while the socket is already OPEN.
    await drive(client, 's2')
    client.resetSessionSeq('s1')
    const s1Reset = await drive(client, 's1')
    expect(lastSubscribe(s1Reset)).toMatchObject({ session_id: 's1', after_seq: 0 })
  })
})
