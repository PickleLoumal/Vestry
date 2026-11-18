import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: vi.fn(async () => 'token') }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => false,
}))

import { type ChatTurnWire, ChatWsClient } from '@/shared/api/ws'
import { ChatTranscriptStore } from '../chatTranscriptStore'

class Socket {
  static OPEN = 1
  static CONNECTING = 0
  static CLOSED = 3
  static instances: Socket[] = []
  readyState = 0
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  sent: Record<string, unknown>[] = []
  constructor() {
    Socket.instances.push(this)
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  send(raw: string) {
    this.sent.push(JSON.parse(raw))
  }
  receive(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
  close() {
    this.readyState = 3
    this.onclose?.()
  }
}
const thread = 'handoff'
const turn = (id: string, status: ChatTurnWire['status'] = 'inProgress'): ChatTurnWire => ({
  id,
  status,
  items: [],
  itemsView: 'full',
  error: null,
  startedAt: 1,
  completedAt: status === 'inProgress' ? null : 2,
  durationMs: null,
})
const started = (id: string, seq: number) => ({
  method: 'turn/started',
  seq,
  params: { threadId: thread, turn: turn(id) },
})
const user = (id: string, seq: number) => ({
  method: 'item/started',
  seq,
  params: {
    threadId: thread,
    turnId: id,
    startedAtMs: 1,
    item: {
      type: 'userMessage',
      id: `user-${id}`,
      clientId: `client-${id}`,
      content: [{ type: 'text', text: id }],
    },
  },
})
const answer = (id: string, seq: number, complete = false) => ({
  method: complete ? 'item/completed' : 'item/started',
  seq,
  params: {
    threadId: thread,
    turnId: id,
    startedAtMs: 1,
    completedAtMs: complete ? 2 : undefined,
    item: {
      type: 'agentMessage',
      id: `answer-${id}`,
      phase: 'final_answer',
      text: complete ? 'complete text' : '',
    },
  },
})
const delta = (id: string, textOffset: number, text: string, seq?: number) => ({
  method: 'item/agentMessage/delta',
  seq,
  params: {
    threadId: thread,
    turnId: id,
    itemId: `answer-${id}`,
    delta: text,
    textOffset,
  },
})
const finished = (id: string, seq: number) => ({
  method: 'turn/completed',
  seq,
  params: { threadId: thread, turn: turn(id, 'completed') },
})
const flush = async () => {
  for (let index = 0; index < 10; index++) await Promise.resolve()
}
const cleanups: (() => void)[] = []
beforeEach(() => {
  vi.useFakeTimers()
  Socket.instances = []
  vi.stubGlobal('WebSocket', Socket)
})
afterEach(() => {
  cleanups.splice(0).forEach((cleanup) => cleanup())
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function connect(blockPublication = false) {
  const store = new ChatTranscriptStore()
  store.beginReplay(thread)
  let finishPublication = () => {}
  const publication = blockPublication
    ? new Promise<void>((resolve) => {
        finishPublication = resolve
      })
    : Promise.resolve()
  const client = new ChatWsClient({
    onCanonicalNotification: (message, seq) => store.ingestCanonical(thread, message, seq),
    onTransientNotification: (message) => store.ingestTransientCanonical(thread, message),
    onSessionState: (state) => store.applySessionState(thread, state),
    onReplayComplete: async (seq) => {
      await publication
      await store.completeReplayAsync(thread, seq)
    },
  })
  await client.connect(thread)
  const socket = Socket.instances[0]
  socket.open()
  cleanups.push(() => {
    client.close()
    store.clearAll()
  })
  return { store, client, socket, finishPublication }
}

it('publishes resident snapshots after durable replay, deduplicates queued UTF-16 deltas and keeps Stop RPC independent', async () => {
  const { store, client, socket, finishPublication } = await connect(true)
  socket.receive(started('live', 101))
  socket.receive(user('live', 102))
  socket.receive(answer('live', 103))
  socket.receive({
    method: 'vestry/session/state',
    params: { sessionId: thread, activeTurnId: 'live' },
  })
  socket.receive({
    method: 'vestry/replay/completed',
    params: { seq: 110, beforeSequence: 101, hasMore: true },
  })
  socket.receive(delta('live', 0, 'A😀B'))
  socket.receive(delta('live', 0, 'A'))
  socket.receive(delta('live', 1, '😀'))
  socket.receive(delta('live', 3, 'B'))
  socket.receive(delta('live', 4, 'C'))
  let stopped = false
  const stop = client
    .request({ id: 'stop', method: 'turn/interrupt', params: { threadId: thread, turnId: 'live' } })
    .then(() => {
      stopped = true
    })
  socket.receive({ id: 'stop', result: {} })
  await flush()
  expect(stopped).toBe(true)
  expect(store.getSnapshot(thread).historyReady).toBe(false)
  finishPublication()
  await flush()
  await vi.advanceTimersByTimeAsync(40)
  expect(store.getSnapshot(thread).messages.at(-1)?.content).toBe('A😀BC')
  expect(store.exportReplica(thread).replaySeq).toBe(110)
  socket.receive(answer('live', 111, true))
  socket.receive(finished('live', 112))
  await vi.advanceTimersByTimeAsync(40)
  expect(store.getSnapshot(thread).activeRunId).toBeNull()
  await stop
})

it('reconstructs an item started after replay H from its buffered start and deltas', async () => {
  const { store, socket } = await connect()
  socket.receive(started('live', 101))
  socket.receive(user('live', 102))
  socket.receive({
    method: 'vestry/session/state',
    params: { sessionId: thread, activeTurnId: 'live' },
  })
  socket.receive({ method: 'vestry/replay/completed', params: { seq: 102 } })
  // Actor captured this new item's resident snapshot before draining post-H records.
  socket.receive(delta('live', 0, 'before-drain'))
  socket.receive(answer('live', 103))
  socket.receive(delta('live', 0, 'before-'))
  socket.receive(delta('live', 7, 'drain'))
  socket.receive(delta('live', 12, '+live'))
  await flush()
  await vi.advanceTimersByTimeAsync(40)
  expect(store.getSnapshot(thread).messages.at(-1)?.content).toBe('before-drain+live')
  expect(store.exportReplica(thread).replaySeq).toBe(103)
})

it('prepends an older page without replacing text or active turn changed during the page fold', async () => {
  const { store, socket } = await connect()
  socket.receive(started('live', 1001))
  socket.receive(user('live', 1002))
  socket.receive(answer('live', 1003))
  socket.receive({
    method: 'vestry/session/state',
    params: { sessionId: thread, activeTurnId: 'live' },
  })
  socket.receive({ method: 'vestry/replay/completed', params: { seq: 1003 } })
  await flush()
  socket.receive(delta('live', 0, 'first'))
  await vi.advanceTimersByTimeAsync(40)
  const notifications = Array.from({ length: 60 }, (_, index) => {
    const id = `older-${index}`
    const seq = index * 5 + 1
    return [
      started(id, seq),
      user(id, seq + 1),
      answer(id, seq + 2),
      answer(id, seq + 3, true),
      finished(id, seq + 4),
    ]
  }).flat()
  const prepend = store.prependHistoryPage(
    thread,
    ChatWsClient.parseHistoryNotifications(notifications),
    {}
  )
  socket.receive(delta('live', 5, '+during-page'))
  await vi.runAllTimersAsync()
  await prepend
  expect(store.getSnapshot(thread).messages).toHaveLength(122)
  expect(store.getSnapshot(thread).messages.at(-1)?.content).toBe('first+during-page')
  expect(store.getSnapshot(thread).activeRunId).toBe('live')
  expect(store.exportReplica(thread).replaySeq).toBe(1003)
})


it('discards an old page still folding and an out-of-order checkpoint after rollback', async () => {
  const { store, socket } = await connect()
  socket.receive(started('hidden', 1))
  socket.receive(user('hidden', 2))
  socket.receive(finished('hidden', 3))
  socket.receive({ method: 'vestry/replay/completed', params: { seq: 3 } })
  await flush()
  const old = store.exportReplica(thread)
  const follower = new ChatTranscriptStore()
  expect(follower.importReplica(thread, old)).toBe(true)
  const page = store.prependHistoryPage(thread,
    ChatWsClient.parseHistoryNotifications([started('older', 1), user('older', 2), finished('older', 3)]),
    {})
  store.beginReplay(thread, 4)
  expect(store.getSnapshot(thread)).toMatchObject({ messages: [], historyRevision: 4, historyReady: false })
  store.completeReplay(thread, 4)
  const current = store.exportReplica(thread)
  expect(follower.importReplica(thread, current)).toBe(true)
  expect(follower.importReplica(thread, old)).toBe(true)
  await page
  for (const view of [store, follower]) {
    expect(view.getSnapshot(thread)).toMatchObject({ messages: [], historyRevision: 4, historyReady: true })
  }
  follower.clearAll()
})
