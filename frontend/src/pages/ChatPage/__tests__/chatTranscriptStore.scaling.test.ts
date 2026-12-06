import { createClientTextAnswer } from '@vestry/runtime-contracts'
import type { CanonicalChatNotification, ChatItemDeltaMessage, ChatTurnWire } from '@/shared/api/ws'
import { afterEach, expect, it, vi } from 'vitest'
import { chatPageActions } from '../chatPageReducer'
import { type ChatTranscriptFrame, ChatTranscriptStore } from '../chatTranscriptStore'

const threadId = 'scaling'
const frames = (index: number): CanonicalChatNotification[] => {
  const id = `turn-${index}`
  const turn = (status: ChatTurnWire['status']): ChatTurnWire => ({
    id,
    items: [],
    itemsView: 'full',
    error: null,
    status,
    startedAt: index + 1,
    completedAt: status === 'completed' ? index + 2 : null,
    durationMs: null,
  })
  return [
    { type: 'turn/started', threadId, turn: turn('inProgress') },
    {
      type: 'item/started',
      threadId,
      turnId: id,
      startedAtMs: index + 1,
      item: {
        type: 'userMessage',
        id: `user-${index}`,
        clientId: `client-${index}`,
        content: [{ type: 'text', text: 'Question' }],
      },
    },
    {
      type: 'item/started',
      threadId,
      turnId: id,
      startedAtMs: index + 1,
      item: {
        type: 'agentMessage',
        id: `answer-${index}`,
        phase: 'final_answer',
        text: '',
      },
    },
    {
      type: 'item/completed',
      threadId,
      turnId: id,
      completedAtMs: index + 2,
      item: {
        type: 'agentMessage',
        id: `answer-${index}`,
        phase: 'final_answer',
        text: 'Full answer',
      },
    },
    { type: 'turn/completed', threadId, turn: turn('completed') },
  ]
}
const stores: ChatTranscriptStore[] = []
const makeStore = () => {
  const store = new ChatTranscriptStore()
  stores.push(store)
  return store
}
afterEach(() => {
  stores.splice(0).forEach((store) => store.clearAll())
  vi.useRealTimers()
})

it('copies historical rows once at the replay publication boundary, including client identities', () => {
  const store = makeStore()
  store.beginReplay(threadId)
  let sequence = 0
  for (let index = 0; index < 1000; index++)
    for (const frame of frames(index)) store.ingestCanonical(threadId, frame, ++sequence)
  const published = vi.fn()
  store.subscribeSession(threadId, published)
  let copiedRows = 0
  const original = Array.prototype.slice
  const slice = vi.spyOn(Array.prototype, 'slice').mockImplementation(function (
    this: unknown[],
    ...args: [number?, number?]
  ) {
    if (this[0] && typeof this[0] === 'object' && 'role' in this[0]) copiedRows += this.length
    return original.apply(this, args)
  })
  try {
    store.completeReplay(threadId, sequence)
  } finally {
    slice.mockRestore()
  }
  expect(store.getSnapshot(threadId).messages).toHaveLength(2000)
  expect(copiedRows).toBeLessThanOrEqual(4000)
  expect(published).toHaveBeenCalledOnce()
})

it('notifies only the changed message and keeps page selectors asleep during streamed text', () => {
  vi.useFakeTimers()
  const store = makeStore()
  store.reset(threadId)
  frames(0).forEach((frame, index) => store.ingestCanonical(threadId, frame, index + 1))
  frames(1)
    .slice(0, 3)
    .forEach((frame, index) => store.ingestCanonical(threadId, frame, index + 6))
  const messages = store.getSnapshot(threadId).messages
  const oldId = messages[1]!.id
  const liveId = messages.at(-1)!.id
  const page = store.getPageSnapshot(threadId)
  const pageChanged = vi.fn(),
    oldChanged = vi.fn(),
    liveChanged = vi.fn()
  store.subscribePage(threadId, pageChanged)
  store.subscribeMessage(threadId, oldId, oldChanged)
  store.subscribeMessage(threadId, liveId, liveChanged)
  for (let index = 0; index < 20; index++) {
    store.ingestTransientCanonical(threadId, {
      type: 'item/agentMessage/delta',
      threadId,
      turnId: 'turn-1',
      itemId: 'answer-1',
      delta: 'x',
      textOffset: index,
    })
    vi.advanceTimersByTime(20)
  }
  expect(store.getMessage(threadId, liveId)?.content).toBe('x'.repeat(20))
  expect(store.getPageSnapshot(threadId)).toBe(page)
  expect(pageChanged).not.toHaveBeenCalled()
  expect(oldChanged).not.toHaveBeenCalled()
  expect(liveChanged).toHaveBeenCalled()
  expect(store.exportReplica(threadId).replaySeq).toBe(8)
})

it('avoids notifying either the message or the page on reasoning text deltas', () => {
  vi.useFakeTimers()
  const store = makeStore()
  store.reset(threadId)
  frames(0).slice(0, 2).forEach((frame, i) => store.ingestCanonical(threadId, frame, i + 1))
  store.ingestCanonical(threadId, {
    type: 'item/started', threadId, turnId: 'turn-0', startedAtMs: 2,
    item: { type: 'reasoning', id: 'summary', summary: ['First'], content: [] },
  }, 3)
  vi.runAllTimers()
  const id = store.getSnapshot(threadId).messages.at(-1)!.id
  const page = store.getPageSnapshot(threadId)
  const changed = vi.fn()
  const rowChanged = vi.fn()
  store.subscribeMessage(threadId, id, rowChanged)
  store.subscribePage(threadId, changed)
  store.ingestTransientCanonical(threadId, {
    type: 'item/reasoning/summaryTextDelta', threadId, turnId: 'turn-0',
    itemId: 'summary', summaryIndex: 0, textOffset: 5, delta: ' step',
  })
  vi.runAllTimers()
  expect(changed).not.toHaveBeenCalled()
  expect(store.getPageSnapshot(threadId)).toBe(page)
  expect(store.getMessage(threadId, id)?.runTimeline).toContainEqual(
    { kind: 'reasoning_summary', itemId: 'summary', completedAtMs: null }
  )
  expect(rowChanged).not.toHaveBeenCalled()
})

it('deduplicates overlapping UTF-16 snapshots and lets completed items repair lost transient text', () => {
  vi.useFakeTimers()
  const store = makeStore()
  store.reset(threadId)
  frames(0)
    .slice(0, 3)
    .forEach((frame, index) => store.ingestCanonical(threadId, frame, index + 1))
  const delta = (textOffset: number, delta: string): ChatItemDeltaMessage => ({
    type: 'item/agentMessage/delta',
    threadId,
    turnId: 'turn-0',
    itemId: 'answer-0',
    textOffset,
    delta,
  })
  store.ingestTransientCanonical(threadId, delta(0, 'A😀'))
  store.ingestTransientCanonical(threadId, delta(3, 'B'))
  store.ingestCanonical(threadId, delta(0, 'A😀B中文'), 4)
  store.ingestTransientCanonical(threadId, delta(4, '中文'))
  vi.advanceTimersByTime(20)
  expect(store.getSnapshot(threadId).messages.at(-1)?.content).toBe('A😀B中文')
  store.ingestCanonical(threadId, frames(0)[3]!, 5)
  vi.advanceTimersByTime(20)
  expect(
    store.exportReplica(threadId).runtime.activeRun?.canonicalItems.get('answer-0')
  ).toMatchObject({ text: 'Full answer' })
  const answer = createClientTextAnswer({
    text: 'Full answer',
    documentId: 'full',
    sessionId: threadId,
    runId: 'turn-0',
  })
  store.ingestSidecarEnvelope(threadId, {
    globalSeq: 6,
    event: {
      event: 'answer_document',
      run_id: 'turn-0',
      sequence: 6,
      node: null,
      ...answer,
      final_response_identity: {
        item_id: 'answer-0',
        response_id: null,
        output_index: 0,
        provider_turn: 0,
        phase: 'final_answer',
      },
    },
  })
  expect(store.getSnapshot(threadId).messages.at(-1)?.content).toBe('Full answer')
})

it('preserves paged history and row identities when a newer owner replica arrives', async () => {
  const owner = makeStore(),
    follower = makeStore()
  owner.reset(threadId)
  frames(1).forEach((frame, index) => owner.ingestCanonical(threadId, frame, index + 6))
  follower.importReplica(threadId, owner.exportReplica(threadId))
  const page: ChatTranscriptFrame[] = frames(0).map((notification, index) => ({
    kind: 'canonical',
    notification,
    globalSeq: index + 1,
  }))
  await follower.prependHistoryPage(threadId, page, {})
  const before = follower
    .getSnapshot(threadId)
    .messages.map((row) => ({ id: row.id, turn: row.interactionId, role: row.role }))
  frames(2)
    .slice(0, 3)
    .forEach((frame, index) => owner.ingestCanonical(threadId, frame, index + 11))
  follower.importReplica(threadId, owner.exportReplica(threadId))
  const after = follower.getSnapshot(threadId).messages
  expect(
    after.slice(0, 4).map((row) => ({ id: row.id, turn: row.interactionId, role: row.role }))
  ).toEqual(before)
  expect(new Set(after.map((row) => row.id)).size).toBe(after.length)
  expect(after.at(-1)?.interactionId).toBe('turn-2')
})

it('does not copy or materialize 20,000 loaded rows on point publications', () => {
  const store = makeStore()
  store.beginReplay(threadId)
  let sequence = 0
  for (let index = 0; index < 10000; index++)
    for (const frame of frames(index)) store.ingestCanonical(threadId, frame, ++sequence)
  store.completeReplay(threadId, sequence)
  frames(10000)
    .slice(0, 3)
    .forEach((frame) => store.ingestCanonical(threadId, frame, ++sequence))
  const previous = store.getSnapshot(threadId)
  const id = previous.messages.at(-1)!.id
  store.getPageSnapshot(threadId)
  store.subscribePage(threadId, () => {})
  store.subscribeMessage(threadId, id, () => {})
  let wholeHistoryOperations = 0
  const originalSlice = Array.prototype.slice,
    originalMap = Array.prototype.map
  const slice = vi.spyOn(Array.prototype, 'slice').mockImplementation(function (
    this: unknown[],
    ...args: [number?, number?]
  ) {
    if (this.length > 20000) wholeHistoryOperations++
    return originalSlice.apply(this, args)
  })
  const map = vi.spyOn(Array.prototype, 'map').mockImplementation(function (
    this: unknown[],
    callback: (value: unknown, index: number, array: unknown[]) => unknown,
    thisArg?: unknown
  ) {
    if (this.length > 20000) wholeHistoryOperations++
    return originalMap.call(this, callback, thisArg)
  })
  try {
    for (let index = 0; index < 100; index++)
      store.dispatch(
        threadId,
        chatPageActions.setCanonicalAssistantItem(id, 'answer-10000', `Delta ${index}`, 'live')
      )
  } finally {
    slice.mockRestore()
    map.mockRestore()
  }
  expect(wholeHistoryOperations).toBe(0)
  expect(previous.messages.at(-1)?.content).toBe('')
  expect(store.getMessage(threadId, id)?.content).toBe('Delta 99')
  const latest = store.getSnapshot(threadId)
  expect(latest.messages).not.toBe(previous.messages)
  expect(latest.messages[0]).toBe(previous.messages[0])
  expect(store.getSnapshot(threadId)).toBe(latest)
})

it('repairs missing commentary deltas from the complete terminal item', () => {
  vi.useFakeTimers()
  const store = makeStore()
  store.reset(threadId)
  store.ingestCanonical(threadId, frames(0)[0]!, 1)
  store.ingestCanonical(
    threadId,
    {
      type: 'item/started',
      threadId,
      turnId: 'turn-0',
      startedAtMs: 1,
      item: { type: 'agentMessage', id: 'commentary', phase: 'commentary', text: '' },
    },
    2
  )
  store.ingestTransientCanonical(threadId, {
    type: 'item/agentMessage/delta',
    threadId,
    turnId: 'turn-0',
    itemId: 'commentary',
    textOffset: 0,
    delta: 'Partial',
  })
  store.ingestCanonical(
    threadId,
    {
      type: 'item/completed',
      threadId,
      turnId: 'turn-0',
      completedAtMs: 2,
      item: {
        type: 'agentMessage',
        id: 'commentary',
        phase: 'commentary',
        text: 'Complete commentary including the missing suffix',
      },
    },
    3
  )
  vi.runAllTimers()
  expect(store.getSnapshot(threadId).messages[0]?.runTimeline).toContainEqual(
    expect.objectContaining({
      kind: 'commentary',
      text: 'Complete commentary including the missing suffix',
    })
  )
})
