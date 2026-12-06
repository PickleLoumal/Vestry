import historyParityCases from './fixtures/compact-history-parity.json'
import { serialize } from 'node:v8'
import { type RuntimeEnvelope, parseRuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification, ChatTurnWire } from '@/shared/api/ws'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '../chatTranscriptStore'

it('preserves cached messages when bootstrap fails and forwards the failure to a replica', () => {
  const owner = new ChatTranscriptStore()
  owner.beginReplay('thread-1')
  owner.completeReplay('thread-1', 0)
  owner.startLocalTurn('thread-1', { requestId: 'cached-message', query: 'Cached history' })
  const messages = owner.getSnapshot('thread-1').messages
  owner.failReplay('thread-1', 'Cannot load this conversation')
  expect(owner.getSnapshot('thread-1').messages).toBe(messages)
  const follower = new ChatTranscriptStore()
  follower.importReplica('thread-1', owner.exportReplica('thread-1'))
  expect(follower.getSnapshot('thread-1').historyError).toBe('Cannot load this conversation')
  expect(follower.getSnapshot('thread-1').messages).toEqual(messages)
  const changed = vi.fn()
  const unsubscribe = owner.subscribe(changed)
  owner.completeReplay('thread-1', 0)
  expect(owner.getSnapshot('thread-1').historyError).toBeNull()
  expect(changed).toHaveBeenCalled()
  unsubscribe()
  owner.failReplay('thread-1', 'Retry required')
  owner.beginReplay('thread-1')
  expect(owner.getSnapshot('thread-1').historyError).toBeNull()
  owner.clearAll()
  follower.clearAll()
})

const turn = (id: string, status: ChatTurnWire['status']): ChatTurnWire => ({
  id,
  items: [],
  itemsView: 'full',
  error: null,
  status,
  startedAt: 1,
  completedAt: status === 'inProgress' ? null : 2,
  durationMs: status === 'inProgress' ? null : 1000,
})

const canonicalTurn = (
  type: 'turn/started' | 'turn/completed',
  status: ChatTurnWire['status']
): CanonicalChatNotification => ({
  type,
  threadId: 'thread-1',
  turn: turn('turn-1', status),
})

const financialMissionProjection = () => ({
  mission: {
    id: 'mission-1',
    user_id: 'user-1',
    ledger_id: 'ledger-1',
    origin_session_id: 'thread-1',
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

const succeededToolOutcome = {
  schema_version: 2 as const,
  kind: 'succeeded' as const,
  execution_state: 'completed' as const,
  side_effect_state: 'none' as const,
  response_action: 'continue' as const,
  error_code: null,
}

const flow = (): CanonicalChatNotification[] => [
  canonicalTurn('turn/started', 'inProgress'),
  {
    type: 'item/started',
    threadId: 'thread-1',
    turnId: 'turn-1',
    startedAtMs: 1,
    item: {
      type: 'userMessage',
      id: 'user-1',
      clientId: null,
      content: [{ type: 'text', text: 'Question' }],
    },
  },
  {
    type: 'item/started',
    threadId: 'thread-1',
    turnId: 'turn-1',
    startedAtMs: 2,
    item: { type: 'reasoning', id: 'reason-1', summary: [], content: [] },
  },
  {
    type: 'item/reasoning/textDelta',
    threadId: 'thread-1',
    turnId: 'turn-1',
    itemId: 'reason-1',
    contentIndex: 0,
    delta: 'Partial reasoning',
  },
  {
    type: 'item/started',
    threadId: 'thread-1',
    turnId: 'turn-1',
    startedAtMs: 3,
    item: {
      type: 'agentMessage',
      id: 'answer-1',
      text: '',
      phase: 'final_answer',
    },
  },
  {
    type: 'item/agentMessage/delta',
    threadId: 'thread-1',
    turnId: 'turn-1',
    itemId: 'answer-1',
    delta: 'Final answer',
  },
  {
    type: 'item/completed',
    threadId: 'thread-1',
    turnId: 'turn-1',
    completedAtMs: 4,
    item: {
      type: 'agentMessage',
      id: 'answer-1',
      text: 'Final answer',
      phase: 'final_answer',
    },
  },
  canonicalTurn('turn/completed', 'completed'),
]

const ingestFlow = (
  target: ChatTranscriptStore,
  notifications = flow(),
  startGlobalSeq = 1
): void => {
  notifications.forEach((notification, index) => {
    target.ingestCanonical('thread-1', notification, startGlobalSeq + index)
  })
}

let store: ChatTranscriptStore
beforeEach(() => {
  store = new ChatTranscriptStore()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('ChatTranscriptStore canonical projection', () => {
  it('keeps server message instants when the same conversation is replayed later', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-16T01:00:00Z'))
    ingestFlow(store)
    const timestamps = store.getSnapshot('thread-1').messages.map((message) => message.timestamp)
    expect(timestamps).toEqual([
      new Date(1).toISOString(),
      new Date(4).toISOString(),
    ])

    vi.setSystemTime(new Date('2026-10-20T01:00:00Z'))
    const replay = new ChatTranscriptStore()
    replay.beginReplay('thread-1')
    ingestFlow(replay)
    replay.completeReplay('thread-1', flow().length)
    expect(replay.getSnapshot('thread-1').messages.map((message) => message.timestamp)).toEqual(timestamps)
    replay.clearAll()
  })

  it('coalesces 1000 final-answer deltas while publishing first text immediately', () => {
    vi.useFakeTimers()
    ingestFlow(store, flow().slice(0, 6))
    const first = store.getSnapshot('thread-1')
    expect(first.messages.at(-1)?.content).toBe('Final answer')
    const listener = vi.fn()
    const unsubscribe = store.subscribe(listener)
    for (let index = 0; index < 1000; index++) {
      store.ingestCanonical(
        'thread-1',
        { ...flow()[5], delta: 'x' } as CanonicalChatNotification,
        index + 7
      )
    }
    expect(store.getSnapshot('thread-1')).toBe(first)
    expect(listener).not.toHaveBeenCalled()
    vi.advanceTimersByTime(16)
    expect(listener).toHaveBeenCalledTimes(1)
    expect(store.getSnapshot('thread-1').messages.at(-1)?.content).toBe(
      `Final answer${'x'.repeat(1000)}`
    )
    unsubscribe()
    store.clearAll()
  })

  it.each(['completed', 'interrupted', 'failed'] as const)(
    'flushes the full answer on %s without a late timer mutation',
    (status) => {
      vi.useFakeTimers()
      ingestFlow(store, flow().slice(0, 6))
      store.ingestCanonical(
        'thread-1',
        { ...flow()[5], delta: ' tail' } as CanonicalChatNotification,
        7
      )
      store.ingestCanonical('thread-1', canonicalTurn('turn/completed', status), 8)
      const terminal = store.getSnapshot('thread-1')
      expect(terminal.messages.at(-1)?.content).toBe('Final answer tail')
      vi.runAllTimers()
      expect(store.getSnapshot('thread-1')).toBe(terminal)
      store.clearAll()
    }
  )

  it('checkpoint size follows complete content rather than token chunk count', () => {
    vi.useFakeTimers()
    const checkpointFor = (chunks: number) => {
      const target = new ChatTranscriptStore()
      target.reset('thread-1')
      ingestFlow(target, flow().slice(0, 5))
      for (let index = 0; index < chunks; index++) {
        target.ingestCanonical(
          'thread-1',
          {
            ...flow()[5],
            delta: 'x'.repeat(10_000 / chunks),
          } as CanonicalChatNotification,
          index + 6
        )
      }
      const checkpoint = target.exportReplica('thread-1')
      target.clearAll()
      return checkpoint
    }
    const single = checkpointFor(1)
    const fragmented = checkpointFor(10_000)
    expect(fragmented.snapshot.messages.at(-1)?.content).toBe('x'.repeat(10_000))
    expect(fragmented.runtime.seenFrameKeys).toEqual({
      canonical: [[1, 10_005]],
    })
    expect(Math.abs(serialize(fragmented).byteLength - serialize(single).byteLength)).toBeLessThan(
      100
    )
  })

  it('checkpoints pending text, resumes deltas, deduplicates old frames and isolates copies', () => {
    vi.useFakeTimers()
    store.reset('thread-1')
    ingestFlow(store, flow().slice(0, 6))
    store.ingestCanonical(
      'thread-1',
      { ...flow()[5], delta: ' tail' } as CanonicalChatNotification,
      7
    )
    // Exercise a synchronous checkpoint request from a subscriber while draining.
    const unsubscribe = store.subscribe(() => store.exportReplica('thread-1'))
    const checkpoint = store.exportReplica('thread-1')
    unsubscribe()
    expect(checkpoint.snapshot.messages.at(-1)?.content).toBe('Final answer tail')
    expect(checkpoint).not.toHaveProperty('frames')
    const follower = new ChatTranscriptStore()
    follower.importReplica('thread-1', checkpoint)
    follower.ingestCanonical('thread-1', flow()[5], 6)
    follower.ingestCanonical(
      'thread-1',
      { ...flow()[5], delta: ' continued' } as CanonicalChatNotification,
      8
    )
    expect(follower.exportReplica('thread-1').snapshot.messages.at(-1)?.content).toBe(
      'Final answer tail continued'
    )
    expect(store.getSnapshot('thread-1').messages.at(-1)?.content).toBe('Final answer tail')
    checkpoint.snapshot.messages.length = 0
    expect(follower.getSnapshot('thread-1').messages.length).toBeGreaterThan(0)
    follower.importReplica('thread-1', checkpoint) // Older checkpoint cannot roll back newer data.
    expect(follower.getSnapshot('thread-1').messages.at(-1)?.content).toBe(
      'Final answer tail continued'
    )
    store.clearAll()
    follower.clearAll()
  })

  it('never publishes raw reasoning deltas to the displayed message', () => {
    vi.useFakeTimers()
    ingestFlow(store, flow().slice(0, 4))
    const first = store.getSnapshot('thread-1').messages.at(-1)
    for (let i = 0; i < 100; i++) {
      store.ingestCanonical('thread-1', {...flow()[3], delta: 'private reasoning'} as CanonicalChatNotification, i + 5)
    }
    vi.runAllTimers()
    expect(store.getSnapshot('thread-1').messages.at(-1)).toBe(first)
    expect(JSON.stringify(first)).not.toContain('Partial reasoning')
    store.clearAll()
  })

  it('consumes only reasoning lifecycle events and keeps live and replayed history identical', () => {
    vi.useFakeTimers()
    const laterCommentary: CanonicalChatNotification = {
      type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 3,
      item: { type: 'agentMessage', id: 'comment', phase: 'commentary', text: 'Checking the report.' },
    }
    const sealed: CanonicalChatNotification = {
      type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 100,
      item: { type: 'reasoning', id: 'reason-1', summary: ['A😀 B', '第二段。'], content: ['private detail'] },
    }
    const frames = [...flow().slice(0, 4), laterCommentary]
    ingestFlow(store, frames)
    const delta = (summaryIndex: number, textOffset: number, text: string) =>
      store.ingestTransientCanonical('thread-1', {
        type: 'item/reasoning/summaryTextDelta', threadId: 'thread-1', turnId: 'turn-1',
        itemId: 'reason-1', summaryIndex, delta: text, textOffset,
      })
    delta(0, 0, 'A😀')
    delta(1, 0, '第二段')
    delta(0, 0, 'A😀') // Reconnect snapshot overlaps the live text.
    delta(0, 3, ' B')
    vi.runAllTimers()
    const timeline = () => store.getSnapshot('thread-1').messages.at(-1)?.runTimeline
    expect(timeline()).toMatchObject([
      { kind: 'reasoning_summary', itemId: 'reason-1', completedAtMs: null },
      { kind: 'commentary', text: 'Checking the report.' },
    ])
    const terminal = canonicalTurn('turn/completed', 'completed')
    store.ingestCanonical('thread-1', sealed, 6)
    store.ingestCanonical('thread-1', terminal, 7)
    expect(timeline()?.map(item => item.kind)).toEqual(['commentary'])
    expect(JSON.stringify(timeline())).not.toContain('第二段')
    const replay = new ChatTranscriptStore()
    replay.beginReplay('thread-1')
    ingestFlow(replay, [...frames, sealed, terminal])
    replay.completeReplay('thread-1', 7)
    expect(replay.getSnapshot('thread-1').messages.at(-1)?.runTimeline).toEqual(timeline())
    expect(JSON.stringify(timeline())).not.toContain('private detail')
    replay.clearAll()
  })

  it('restores commentary to its opening sequence and retains tool receipt times for grouping', () => {
    vi.useFakeTimers()
    const scope = {threadId: 'thread-1', turnId: 'turn-1'}
    const commentary = {type: 'agentMessage', phase: 'commentary', id: 'comment', text: ''} as const
    const command = {type: 'commandExecution', id: 'cmd', command: 'calculate', cwd: '/', aggregatedOutput: '',
      exitCode: null, durationMs: null, status: 'inProgress'} as const
    const frames: CanonicalChatNotification[] = [
      ...flow().slice(0, 2),
      {...scope, type: 'item/started', startedAtMs: 10, item: commentary},
      {...scope, type: 'item/started', startedAtMs: 12, item: command},
      {...scope, type: 'item/completed', completedAtMs: 30, item: {...command, status: 'completed', exitCode: 0}},
      {...scope, type: 'item/completed', completedAtMs: 35, item: {...commentary, text: 'I found the receipt.'}},
      canonicalTurn('turn/completed', 'completed'),
    ]
    for (const replay of [false, true]) {
      const target = new ChatTranscriptStore()
      if (replay) target.beginReplay('thread-1')
      ingestFlow(target, frames)
      if (replay) target.completeReplay('thread-1', frames.length)
      vi.runAllTimers()
      expect(target.getSnapshot('thread-1').messages.at(-1)?.runTimeline).toMatchObject([
        {kind: 'commentary', startedAtMs: 10, completedAtMs: 35},
        {kind: 'tool', details: {startedAtMs: 12, completedAtMs: 30}},
      ])
      target.clearAll()
    }
  })

  it('clears the transient thinking indicator on interruption and on an empty historical seal', () => {
    for (const historicalSeal of [false, true]) {
      const target = new ChatTranscriptStore()
      target.beginReplay('thread-1')
      const frames: CanonicalChatNotification[] = [
        ...flow().slice(0, 4),
        { type: 'item/reasoning/summaryTextDelta', threadId: 'thread-1', turnId: 'turn-1',
          itemId: 'reason-1', summaryIndex: 0, textOffset: 0, delta: '已确认付款日期。' },
      ]
      if (historicalSeal) frames.push({
        type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 90,
        item: { type: 'reasoning', id: 'reason-1', summary: [], content: ['private detail'] },
      })
      frames.push(canonicalTurn('turn/completed', historicalSeal ? 'completed' : 'interrupted'))
      ingestFlow(target, frames)
      target.completeReplay('thread-1', frames.length)
      expect(target.getSnapshot('thread-1').messages.at(-1)?.runTimeline).toEqual([])
      target.clearAll()
    }
  })

  it('withdraws a filtered summary and ignores delayed text for the withdrawn window', () => {
    vi.useFakeTimers()
    ingestFlow(store, flow().slice(0, 3))
    const update = {
      type: 'item/reasoning/summaryTextDelta' as const, threadId: 'thread-1', turnId: 'turn-1',
      itemId: 'reason-1', summaryIndex: 0, delta: 'Draft summary', textOffset: 0,
    }
    store.ingestTransientCanonical('thread-1', update)
    const timeline = () => store.getSnapshot('thread-1').messages.at(-1)?.runTimeline
    expect(timeline()?.[0]).toEqual({ kind: 'reasoning_summary', itemId: 'reason-1', completedAtMs: null })
    store.ingestCanonical('thread-1', {
      type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 90,
      item: { type: 'reasoning', id: 'reason-1', summary: [], content: [], summaryRetracted: true },
    }, 4)
    store.ingestTransientCanonical('thread-1', { ...update, textOffset: 13, delta: ' tail' })
    vi.runAllTimers()
    expect(timeline()).toEqual([])
  })

  it.each(['completed', 'interrupted', 'failed'] as const)(
    'keeps private reasoning out of the %s turn',
    (status) => {
      vi.useFakeTimers()
      ingestFlow(store, flow().slice(0, 4))
      store.ingestCanonical(
        'thread-1',
        { ...flow()[3], delta: ' tail' } as CanonicalChatNotification,
        5
      )
      store.ingestCanonical('thread-1', canonicalTurn('turn/completed', status), 6)
      const terminal = store.getSnapshot('thread-1')
      expect(terminal.isProcessing).toBe(false)
      expect(terminal.messages.at(-1)).not.toHaveProperty('reasoningText')
      expect(terminal.messages.at(-1)?.runTimeline ?? []).not.toContainEqual(expect.objectContaining({kind: 'thinking'}))
      vi.runAllTimers()
      expect(store.getSnapshot('thread-1')).toBe(terminal)
      store.clearAll()
    }
  )

  it('replays later user items as ordered steering items in the same turn', () => {
    store.beginReplay('thread-1')
    ingestFlow(
      store,
      [
        canonicalTurn('turn/started', 'inProgress'),
        {
          type: 'item/started',
          threadId: 'thread-1',
          turnId: 'turn-1',
          startedAtMs: 1,
          item: {
            type: 'userMessage',
            id: 'user-1',
            clientId: 'start-client',
            content: [{ type: 'text', text: 'Question' }],
          },
        },
        {
          type: 'item/started',
          threadId: 'thread-1',
          turnId: 'turn-1',
          startedAtMs: 2,
          item: {
            type: 'userMessage',
            id: 'steer-user-item',
            clientId: 'steer-client',
            content: [{ type: 'text', text: 'Change direction' }],
          },
        },
        canonicalTurn('turn/completed', 'completed'),
      ],
      1
    )
    store.completeReplay('thread-1', 4)

    const snapshot = store.getSnapshot('thread-1')
    expect(snapshot.messages.map((message) => message.content)).toEqual(['Question', ''])
    expect(snapshot.messages[1]?.runTimeline).toContainEqual({
      kind: 'steering_user_message',
      itemId: 'steer-user-item',
      targetTurnId: 'turn-1',
      clientUserMessageId: 'steer-client',
      content: 'Change direction',
      mentions: undefined,
      timestamp: new Date(2).toISOString(),
    })
  })

  it('uses the canonical item id when the user message has no clientId', () => {
    store.startLocalTurn('thread-1', {
      requestId: 'start-client',
      query: 'Question',
    })
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)


    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'userMessage',
          id: 'server-steer-without-client-id',
          content: [{ type: 'text', text: 'Use Chinese' }],
        },
      },
      2
    )

    const snapshot = store.getSnapshot('thread-1')
    expect(snapshot.messages.map((message) => message.content)).toEqual(['Question', ''])
    expect(snapshot.messages[1]?.runTimeline).toContainEqual({
      kind: 'steering_user_message',
      itemId: 'server-steer-without-client-id',
      targetTurnId: 'turn-1',
      clientUserMessageId: undefined,
      content: 'Use Chinese',
      mentions: undefined,
      timestamp: new Date(2).toISOString(),
    })
  })

  it('builds user, reasoning, and assistant content only from canonical frames', () => {
    ingestFlow(store)

    const snapshot = store.getSnapshot('thread-1')
    expect(snapshot).toMatchObject({
      isProcessing: false,
      lastRunOutcome: 'completed',
      latestAttentionGlobalSeq: 8,
    })
    expect(snapshot.messages.map((message) => message.role)).toEqual(['user', 'strategist'])
    expect(snapshot.messages[1]).toMatchObject({
      content: 'Final answer',
      answerRevealOrigin: 'immediate',
      thinkingStartTime: 1000,
      durationMs: 1000,
      streamComplete: true,
    })
  })

  it('keeps commentary exclusively in Work and final answers exclusively in the answer surface', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'agentMessage',
          id: 'assistant-preamble',
          text: '',
          phase: 'commentary',
        },
      },
      2
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/agentMessage/delta',
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'assistant-preamble',
        delta: 'I will check the ledger.',
      },
      3
    )
    vi.runAllTimers()

    expect(store.getSnapshot('thread-1').messages[0]?.content).toBe('')
    expect(store.getSnapshot('thread-1').messages[0]?.answerItemId).toBeUndefined()
    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline).toEqual([
      expect.objectContaining({
        kind: 'commentary',
        itemId: 'assistant-preamble',
        text: 'I will check the ledger.',
      }),
    ])

    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 4,
        item: {
          type: 'agentMessage',
          id: 'assistant-preamble',
          text: 'I will check the ledger.',
          phase: 'commentary',
          status: 'completed',
        },
      },
      4
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 5,
        item: {
          type: 'agentMessage',
          id: 'assistant-answer',
          text: '',
          phase: 'final_answer',
        },
      },
      5
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/agentMessage/delta',
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'assistant-answer',
        delta: 'The verified answer.',
      },
      6
    )
    vi.runAllTimers()

    const strategist = store.getSnapshot('thread-1').messages[0]
    expect(strategist).toMatchObject({
      answerItemId: 'assistant-answer',
      content: 'The verified answer.',
    })
    expect(strategist?.runTimeline).toEqual([
      expect.objectContaining({
        kind: 'commentary',
        itemId: 'assistant-preamble',
        text: 'I will check the ledger.',
      }),
    ])
  })

  it.each(['commentary', 'final_answer'] as const)(
    'streams provisional prose and resolves its same identity to %s', (phase) => {
      vi.useFakeTimers()
      store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
      store.ingestCanonical('thread-1', {
        type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 2,
        item: { type: 'agentMessage', id: 'provisional', text: '', phase: null },
      }, 2)
      store.ingestCanonical('thread-1', {
        type: 'item/agentMessage/delta', threadId: 'thread-1', turnId: 'turn-1',
        itemId: 'provisional', delta: 'Already visible',
      }, 3)
      vi.runAllTimers()
      expect(store.getSnapshot('thread-1').messages[0]).toMatchObject({
        answerItemId: 'provisional', content: 'Already visible', answerRevealOrigin: 'live',
      })
      store.ingestCanonical('thread-1', {
        type: 'item/agentMessage/delta', threadId: 'thread-1', turnId: 'turn-1',
        itemId: 'provisional', delta: ' while generating',
      }, 4)
      store.ingestCanonical('thread-1', {
        type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 5,
        item: { type: 'agentMessage', id: 'provisional', text: 'Already visible while generating', phase },
      }, 5)
      vi.runAllTimers()
      const message = store.getSnapshot('thread-1').messages[0]
      if (phase === 'final_answer') {
        expect(message).toMatchObject({ answerItemId: 'provisional', content: 'Already visible while generating', answerRevealOrigin: 'live' })
        expect(message?.runTimeline).toEqual([])
      } else {
        expect(message?.answerItemId).toBeUndefined()
        expect(message?.content).toBe('')
        expect(message?.runTimeline).toEqual([expect.objectContaining({ kind: 'commentary', itemId: 'provisional', text: 'Already visible while generating' })])
      }
    }
  )

  it('retracts a provisional answer without reviving a pending delta', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical('thread-1', {
      type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 2,
      item: { type: 'agentMessage', id: 'provisional', text: '', phase: null },
    }, 2)
    for (const [index, delta] of ['First', ' pending'].entries()) store.ingestCanonical('thread-1', {
      type: 'item/agentMessage/delta', threadId: 'thread-1', turnId: 'turn-1', itemId: 'provisional', delta,
    }, 3 + index)
    store.ingestCanonical('thread-1', {
      type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 5,
      item: { type: 'agentMessage', id: 'provisional', text: 'First pending', phase: null, status: 'retracted' },
    }, 5)
    vi.runAllTimers()
    expect(store.getSnapshot('thread-1').messages[0]?.content).toBe('')
    expect(store.getSnapshot('thread-1').messages[0]?.answerItemId).toBeUndefined()
  })

  it('ignores later assistant lifecycle frames whose phase contradicts item/started', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'agentMessage',
          id: 'assistant-answer',
          text: '',
          phase: 'final_answer',
        },
      },
      2
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/agentMessage/delta',
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'assistant-answer',
        delta: 'Visible answer',
      },
      3
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 4,
        item: {
          type: 'agentMessage',
          id: 'assistant-answer',
          text: '',
          phase: 'commentary',
        },
      },
      4
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 5,
        item: {
          type: 'agentMessage',
          id: 'assistant-answer',
          text: 'Visible answer',
          phase: 'commentary',
          status: 'completed',
        },
      },
      5
    )
    vi.runAllTimers()

    const strategist = store.getSnapshot('thread-1').messages[0]
    expect(strategist).toMatchObject({
      answerItemId: 'assistant-answer',
      content: 'Visible answer',
    })
    expect(strategist?.runTimeline).toEqual([])
  })

  it('does not revive a protocol-failed run from a late canonical terminal', () => {
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.reportProtocolViolation('thread-1', 'turn-1', 'assistant phase is missing', 3)

    const failed = store.getSnapshot('thread-1')
    expect(failed).toMatchObject({
      activeRunId: null,
      isProcessing: false,
      lastRunOutcome: 'failed',
    })
    expect(failed.messages.filter((message) => message.role === 'strategist')).toHaveLength(1)
    expect(failed.messages[0]?.runTimeline).toContainEqual(
      expect.objectContaining({
        kind: 'error',
        message: 'Protocol violation: assistant phase is missing',
      })
    )

    store.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'failed'), 2)
    store.applySessionState('thread-1', { active_turn_id: 'turn-1' })

    const afterLateFrames = store.getSnapshot('thread-1')
    expect(afterLateFrames).toMatchObject({
      activeRunId: null,
      isProcessing: false,
      lastRunOutcome: 'failed',
    })
    expect(
      afterLateFrames.messages.filter((message) => message.role === 'strategist')
    ).toHaveLength(1)
  })

  it('clears a retracted final answer only when it is the current answer item', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'agentMessage',
          id: 'assistant-attempt-1',
          text: '',
          phase: 'final_answer',
        },
      },
      2
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/agentMessage/delta',
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'assistant-attempt-1',
        delta: 'Partial answer',
      },
      3
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 4,
        item: {
          type: 'agentMessage',
          id: 'assistant-attempt-2',
          text: '',
          phase: 'final_answer',
        },
      },
      4
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/agentMessage/delta',
        threadId: 'thread-1',
        turnId: 'turn-1',
        itemId: 'assistant-attempt-2',
        delta: 'Replacement answer',
      },
      5
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 6,
        item: {
          type: 'agentMessage',
          id: 'assistant-attempt-1',
          text: 'Partial answer',
          phase: 'final_answer',
          status: 'retracted',
        },
      },
      6
    )
    vi.runAllTimers()

    expect(store.getSnapshot('thread-1').messages[0]).toMatchObject({
      answerItemId: 'assistant-attempt-2',
      content: 'Replacement answer',
    })

    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 7,
        item: {
          type: 'agentMessage',
          id: 'assistant-attempt-2',
          text: 'Replacement answer',
          phase: 'final_answer',
          status: 'retracted',
        },
      },
      7
    )

    expect(store.getSnapshot('thread-1').messages[0]?.content).toBe('')
    expect(store.getSnapshot('thread-1').messages[0]?.answerItemId).toBeUndefined()
  })

  it('preserves sidecar and canonical item arrival order in one Work timeline', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    const activity = (
      sequence: number,
      itemId: string,
      activityKey: 'reviewing_context' | 'starting_analysis'
    ): RuntimeEnvelope => ({
      globalSeq: sequence,
      event: {
        event: 'work_activity',
        run_id: 'turn-1',
        sequence,
        item_id: itemId,
        activity_key: activityKey,
        status: 'completed',
        duration_ms: 1,
        metadata: {},
        source: 'orchestrator',
      },
    })
    store.ingestSidecarEnvelope('thread-1', activity(1, 'work:reviewing', 'reviewing_context'))
    store.ingestSidecarEnvelope('thread-1', activity(2, 'work:starting', 'starting_analysis'))
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 3,
        item: {
          type: 'reasoning',
          id: 'reason-order',
          summary: [],
          content: ['Reasoning'],
        },
      },
      3
    )
    vi.runAllTimers()

    expect(
      store.getSnapshot('thread-1').messages[0]?.runTimeline?.map((item) => item.itemId)
    ).toEqual(['work:reviewing', 'work:starting', 'reason-order'])
    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline?.at(-1)).toEqual({
      kind: 'reasoning_summary', itemId: 'reason-order', completedAtMs: null,
    })
    store.ingestCanonical('thread-1', {
      type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 4,
      item: { type: 'reasoning', id: 'reason-order', summary: [], content: [] },
    }, 4)
    vi.runAllTimers()
    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline?.map(item => item.itemId))
      .toEqual(['work:reviewing', 'work:starting'])
  })

  it('projects compaction as one independent canonical Working item', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical('thread-1', {
      type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 1,
      item: { type: 'reasoning', id: 'reason-before-compaction', summary: [], content: ['Recent work'] },
    }, 2)
    const itemId = 'context-compaction:turn-1:cw_1'

    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'contextCompaction',
          id: itemId,
          source: 'automatic',
          status: 'inProgress',
          durationMs: null,
        },
      },
      3
    )
    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline).toContainEqual({
      kind: 'context_compaction', itemId, source: 'automatic',
      status: 'started', durationMs: null,
    })
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 3,
        item: {
          type: 'contextCompaction',
          id: itemId,
          source: 'automatic',
          status: 'completed',
          durationMs: 42,
        },
      },
      4
    )

    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline).toContainEqual({
      kind: 'context_compaction',
      itemId,
      source: 'automatic',
      status: 'completed',
      durationMs: 42,
    })
    expect(store.getSnapshot('thread-1').messages[0]?.runTimeline?.filter(
      item => item.kind === 'context_compaction'
    )).toHaveLength(1)
    vi.runAllTimers()
  })

  it('projects Mission Board updates identically from live and replay sidecars', () => {
    const liveProjection = vi.fn()
    const replayProjection = vi.fn()
    const live = new ChatTranscriptStore({
      onFinancialMissionUpdated: liveProjection,
    })
    const replay = new ChatTranscriptStore({
      onFinancialMissionUpdated: replayProjection,
    })
    replay.beginReplay('thread-1')
    live.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    replay.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    const mission = financialMissionProjection()
    const envelope: RuntimeEnvelope = {
      globalSeq: 2,
      event: parseRuntimeStreamEvent({
        event: 'financial_mission_updated',
        run_id: 'turn-1',
        sequence: 1,
        cause_call_id: 'call-mission-1',
        mission,
      }),
    }

    live.ingestSidecarEnvelope('thread-1', envelope)
    replay.ingestSidecarEnvelope('thread-1', envelope)

    expect(liveProjection).toHaveBeenCalledWith('thread-1', mission, 2, 'turn-1')
    expect(replayProjection).not.toHaveBeenCalled()
    expect(live.getSnapshot('thread-1').messages[0]?.runTimeline).toEqual([])

    replay.completeReplay('thread-1', 2)
    expect(replayProjection).toHaveBeenCalledWith('thread-1', mission, 2, 'turn-1')
    expect(replay.getSnapshot('thread-1').messages[0]?.runTimeline).toEqual([])
  })

  it('merges a typed tool result into the canonical call row by call_id', () => {
    vi.useFakeTimers()
    const artifact = {
      schema_version: 2 as const,
      artifact_id: 'cell-1:table-1',
      kind: 'table' as const,
      name: 'table.csv',
      mime: 'text/csv',
      sha256: 'a'.repeat(64),
      byte_length: 128,
      content: {
        kind: 'stored' as const,
        href: '/agents/sessions/thread-1/analysis-artifacts/workspace-1/cell-1/table-1',
      },
      source_ids: [],
      evidence_ids: [],
      derivation_ids: [],
    }
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'dynamicToolCall',
          id: 'provider-item-1',
          callId: 'call-ledger-1',
          namespace: null,
          tool: 'ledger_recent_spending_read',
          status: 'inProgress',
          arguments: { months: 3 },
          contentItems: null,
          success: null,
          durationMs: null,
        },
      },
      2
    )
    store.ingestSidecarEnvelope('thread-1', {
      globalSeq: 1,
      event: {
        event: 'tool_result',
        run_id: 'turn-1',
        sequence: 1,
        call_id: 'call-ledger-1',
        item_id: 'provider-item-1',
        tool_name: 'ledger_recent_spending_read',
        status: 'success',
        outcome: succeededToolOutcome,
        summary: 'Loaded recent spending',
        output: { total: 420, currency: 'HKD' },
        artifacts: [artifact],
        duration_ms: 18,
        source: 'orchestrator',
      },
    })
    vi.runAllTimers()

    const tools = store
      .getSnapshot('thread-1')
      .messages[0]?.runTimeline?.filter((item) => item.kind === 'tool')
    expect(tools).toHaveLength(1)
    expect(tools?.[0]).toMatchObject({
      kind: 'tool',
      callId: 'call-ledger-1',
      itemId: 'provider-item-1',
      step: {
        action: 'Completed ledger_recent_spending_read',
        metadata: { status: 'success', summary: 'Loaded recent spending' },
      },
      details: {
        status: 'success',
        arguments: { months: 3 },
        summary: 'Loaded recent spending',
        output: { total: 420, currency: 'HKD' },
        artifacts: [artifact],
        durationMs: 18,
      },
    })
  })

  it('replays evidence frontier additions once and advances proof metadata by version', () => {
    vi.useFakeTimers()
    const replay = new ChatTranscriptStore()
    replay.beginReplay('thread-1')
    const targets = [store, replay]
    targets.forEach((target) =>
      target.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    )
    const toolResult: RuntimeEnvelope = {
      globalSeq: 2,
      event: parseRuntimeStreamEvent({
        event: 'tool_result',
        run_id: 'turn-1',
        sequence: 1,
        call_id: 'call-ledger-1',
        tool_name: 'ledger_recent_spending_read',
        status: 'success',
        outcome: succeededToolOutcome,
        output: {},
        artifacts: [],
      }),
    }
    targets.forEach((target) => target.ingestSidecarEnvelope('thread-1', toolResult))
    const evidence = {
      model_ref: 'v1',
      handle: {
        alias: `e_${'c'.repeat(20)}`,
        evidence_id: 'evidence-balance',
        display_value: 'HKD 420.00',
      },
      item: {
        evidence_id: 'evidence-balance',
        origin_run_id: 'turn-1',
        origin_call_id: 'call-ledger-1',
        tool_name: 'ledger_recent_spending_read',
        source: 'ledger',
        kind: 'fact',
        label: 'Recent spending',
        display_value: 'HKD 420.00',
        quantity: null,
        literal: null,
        source_revision: 'ledger-v1',
        locator: 'spending.total',
        captured_at: null,
        confidence: 1,
        source_authority: 'current_run_live',
        presentations: [],
        source_span_ids: ['evidence-balance:span:1'],
        metadata: {},
      },
    }
    const frontier = (
      version: number,
      proofStatus: 'pending' | 'available' | 'missing',
      added: unknown[]
    ) =>
      parseRuntimeStreamEvent({
        event: 'evidence_frontier_updated',
        run_id: 'turn-1',
        sequence: version,
        frontier_version: version,
        frontier_size: 1,
        cause_call_id: 'call-ledger-1',
        added,
        proof_status: proofStatus,
        proof_attempts: proofStatus === 'pending' ? 0 : 1,
        proof_error_type: proofStatus === 'missing' ? 'Unavailable' : null,
      })

    const envelopes: RuntimeEnvelope[] = [
      { globalSeq: 3, event: frontier(2, 'pending', [evidence]) },
      { globalSeq: 4, event: frontier(2, 'missing', [evidence]) },
      {
        globalSeq: 5,
        event: frontier(3, 'available', [{ ...evidence, model_ref: 'v2' }]),
      },
    ]
    targets.forEach((target) =>
      envelopes.forEach((envelope) => target.ingestSidecarEnvelope('thread-1', envelope))
    )
    replay.completeReplay('thread-1', 5)
    vi.runAllTimers()

    const follower = new ChatTranscriptStore()
    follower.importReplica('thread-1', replay.exportReplica('thread-1'))
    targets.push(follower)
    targets.forEach((target) => {
      const message = target.getSnapshot('thread-1').messages[0]
      expect(message?.liveEvidence?.map((item) => item.item.evidence_id)).toEqual([
        'evidence-balance',
      ])
      expect(message?.liveEvidence?.[0]?.model_ref).toBe('v2')
      const tools = message?.runTimeline?.filter(
        (item) => item.kind === 'tool' && item.callId === 'call-ledger-1'
      )
      // Frontier refreshes update evidence, not the original tool activity.
      expect(tools).toHaveLength(1)
      expect(tools?.[0]).toMatchObject({
        kind: 'tool',
        details: { status: 'success', output: {} },
      })
    })
  })

  it.each([
    ['pending', 'account_reconciliation', 'reconcile_account_balance'],
    ['approved', 'account_reconciliation', 'reconcile_account_balance'],
    ['pending', 'transaction_batch', 'create_transaction'],
    ['approved', 'transaction_batch', 'create_transaction'],
  ] as const)(
    'hydrates a %s %s proposal and refreshes committed writes',
    (status, kind, actionType) => {
      const onDataChanged = vi.fn()
      const localStore = new ChatTranscriptStore({ onDataChanged })
      localStore.reset('thread-1')
      localStore.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
      const envelope: RuntimeEnvelope = {
        globalSeq: 1,
        event: {
          event: 'tool_result',
          run_id: 'turn-1',
          sequence: 1,
          call_id: 'call-reconcile',
          tool_name: 'vql_propose',
          status: 'success',
          outcome: {
            ...succeededToolOutcome,
            side_effect_state: 'possible',
          },
          summary: 'Prepared account reconciliation proposal',
          output: {
            proposal_group: {
              group_id: 'grp-reconcile',
              kind,
              status,
              title: 'Account reconciliation ready',
              summary: '',
              version: status === 'approved' ? 2 : 1,
              approval_grant:
                status === 'approved'
                  ? {
                      mode: 'approve_for_me',
                      grant_id: 'grant',
                      updated_at: '2026-10-13T00:00:00Z',
                    }
                  : null,
              items: [
                {
                  item_id: 'item-reconcile',
                  display_order: 1,
                  action_type: actionType,
                  status,
                  execution_result: status === 'approved' ? { saved: true } : null,
                  current_revision: {
                    revision_id: 'revision-reconcile',
                    summary: 'Reconcile Daily account',
                    details: {},
                    impact_snapshot: {},
                    payload: {},
                    status,
                  },
                },
              ],
            },
          },
          artifacts: [],
          source: 'orchestrator',
        },
      }
    const event = envelope.event
    if (event.event !== 'tool_result') throw new Error('Expected a tool result')
    localStore.ingestCanonical('thread-1', {
      type: 'item/completed',
      threadId: 'thread-1',
      turnId: 'turn-1',
      completedAtMs: 2000,
      item: {
        type: 'dynamicToolCall',
        id: event.call_id,
        callId: event.call_id,
        tool: event.tool_name,
        namespace: null,
        arguments: {},
        status: 'completed',
        success: true,
        output: event.output,
        contentItems: null,
        durationMs: null,
      },
    }, 2)

    expect(localStore.getSnapshot('thread-1').messages[0]?.proposalGroups).toMatchObject([
      { group_id: 'grp-reconcile', kind },
    ])
    expect(onDataChanged).toHaveBeenCalledTimes(status === 'approved' ? 1 : 0)
    expect(localStore.getSnapshot('thread-1').messages[0]?.proposalGroups?.[0]?.approval_grant?.mode).toBe(status === 'approved' ? 'approve_for_me' : undefined)
    const message = localStore.getSnapshot('thread-1').messages[0]
    const [group] = message.proposalGroups!
    localStore.dispatch('thread-1', { type: 'upsert_proposal_group', messageId: message.id, group })
    expect(onDataChanged).toHaveBeenCalledTimes(status === 'approved' ? 1 : 0)
    if (status === 'pending') {
      const approved = { ...group, status: 'approved', items: group.items.map(item => ({ ...item, status: 'approved' })) }
      for (let i = 0; i < 2; i++)
        localStore.dispatch('thread-1', { type: 'upsert_proposal_group', messageId: message.id, group: approved })
      expect(onDataChanged).toHaveBeenCalledTimes(1)
    }
    const follower = new ChatTranscriptStore()
    follower.importReplica('thread-1', localStore.exportReplica('thread-1'))
    expect(follower.getSnapshot('thread-1').messages[0]?.proposalGroups).toEqual(
      localStore.getSnapshot('thread-1').messages[0]?.proposalGroups
    )
  })

  it('refreshes a committed native write once across canonical, sidecar and shell receipts', () => {
    const onDataChanged = vi.fn()
    const store = new ChatTranscriptStore({ onDataChanged })
    store.reset('thread-1')
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    const receipt = { protocol: 'vql/1', committed: true, items: { written: { result_id: 'r-1' } } }
    const complete = (tool: string, output: Record<string, unknown>, seq: number) => {
      store.ingestCanonical('thread-1', {
        type: 'item/completed', threadId: 'thread-1', turnId: 'turn-1', completedAtMs: 2000 + seq,
        item: { type: 'dynamicToolCall', id: tool, callId: tool, tool, namespace: null, arguments: {},
          status: 'completed', success: true, output, contentItems: null, durationMs: null },
      }, seq)
    }
    complete('vql_query', { protocol: 'vql/1', items: {} }, 2)
    complete('vql_describe', { domain: 'account' }, 3)
    complete('analysis_exec', { unlimited: true }, 4)
    expect(onDataChanged).not.toHaveBeenCalled()
    complete('vql_write', receipt, 5)
    store.ingestSidecarEnvelope('thread-1', { globalSeq: 6, event: {
      event: 'tool_result', run_id: 'turn-1', sequence: 6, call_id: 'vql_write', tool_name: 'vql_write',
      status: 'success', outcome: succeededToolOutcome, summary: 'Saved', output: receipt,
      artifacts: [], source: 'orchestrator',
    } })
    complete('analysis_write', { results: [receipt], unlimited: true }, 7)
    expect(onDataChanged).toHaveBeenCalledTimes(1)
    const replica = store.exportReplica('thread-1')
    const followerChange = vi.fn()
    const follower = new ChatTranscriptStore({ onDataChanged: followerChange })
    follower.importReplica('thread-1', replica)
    follower.importReplica('thread-1', replica)
    expect(followerChange).toHaveBeenCalledTimes(1)
    store.beginReplay('thread-1')
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    complete('vql_write', receipt, 5)
    store.completeReplay('thread-1', 5)
    expect(onDataChanged).toHaveBeenCalledTimes(1)
  })

  it.each(['completed', 'interrupted', 'failed'] as const)(
    'closes yielded commands on %s with their own process outcomes in live delivery and replay',
    async status => {
      for (const replaying of [false, true]) {
        const thread = 'thread-1'
        const localStore = new ChatTranscriptStore()
        if (replaying) localStore.beginReplay(thread)
        localStore.ingestCanonical(thread, canonicalTurn('turn/started', 'inProgress'), 1)
        for (const [offset, id] of ['has-receipt', 'missing-receipt'].entries()) {
          localStore.ingestCanonical(thread, {
            type: 'item/completed', threadId: thread, turnId: 'turn-1', completedAtMs: 10,
            item: { type: 'dynamicToolCall', id, callId: id, tool: 'analysis_exec',
              namespace: null, arguments: {cmd: 'python'}, status: 'completed', success: true,
              contentItems: null, durationMs: 10, output: {execution_id: id, status: 'running'} },
          }, 2 + offset)
        }
        localStore.ingestCanonical(thread, {
          type: 'turn/completed', threadId: thread,
          turn: {...turn('turn-1', status), analysisOutcomes: {
            'has-receipt': {status: 'failed', duration_ms: 51986, exit_code: 1,
              error_code: 'command_execution_failed', error_message: null},
          }},
        }, 4)
        if (replaying) await localStore.completeReplayAsync(thread, 4)
        const rows = localStore.getSnapshot(thread).messages.flatMap(m => m.runTimeline ?? [])
          .filter(item => item.kind === 'tool')
        expect(rows).toMatchObject([
          {callId:'has-receipt', details: {output: {status:'failed', duration_ms:51986, exit_code:1}}},
          {callId:'missing-receipt', details: {output: {status:'unknown', duration_ms:null}}},
        ])
        localStore.clearAll()
      }
    }
  )

  it('keeps partial reasoning inactive after interruption without inventing item completion', () => {
    ingestFlow(store, flow().slice(0, 4))
    store.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'interrupted'), 5)

    const snapshot = store.getSnapshot('thread-1')
    const strategist = snapshot.messages.find((message) => message.role === 'strategist')
    expect(snapshot).toMatchObject({
      isProcessing: false,
      lastRunOutcome: 'interrupted',
    })
    expect(strategist).not.toHaveProperty('reasoningText')
    expect(strategist?.runTimeline ?? []).not.toContainEqual(expect.objectContaining({kind: 'thinking'}))
    expect(JSON.stringify(snapshot)).not.toMatch(/cancelled/)
  })

  it('removes a completed empty reasoning window from the canonical timeline', () => {
    vi.useFakeTimers()
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 2,
        item: {
          type: 'reasoning',
          id: 'reason-empty',
          summary: [],
          content: [],
        },
      },
      2
    )
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/completed',
        threadId: 'thread-1',
        turnId: 'turn-1',
        completedAtMs: 3,
        item: {
          type: 'reasoning',
          id: 'reason-empty',
          summary: [],
          content: [],
        },
      },
      3
    )
    vi.runAllTimers()

    const strategist = store
      .getSnapshot('thread-1')
      .messages.find((message) => message.role === 'strategist')
    expect(strategist?.runTimeline).not.toContainEqual(
      expect.objectContaining({ kind: 'thinking', itemId: 'reason-empty' })
    )
  })

  it.each(['completed', 'failed', 'interrupted'] as const)(
    'settles provider retry alerts from the canonical %s outcome in live and replay', (outcome) => {
      vi.useFakeTimers()
      for (const replay of [false, true]) {
        const subject = new ChatTranscriptStore()
        if (replay) subject.beginReplay('thread-1')
        subject.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
        subject.ingestCanonical('thread-1', {
          type: 'error', threadId: 'thread-1', turnId: 'turn-1',
          error: { message: 'Provider stream failed', code: 'PROVIDER_STREAM_ERROR' },
          willRetry: true,
        }, 2)
        if (!replay) {
          vi.runAllTimers()
          expect(subject.getSnapshot('thread-1').isProcessing).toBe(true)
          expect(subject.getSnapshot('thread-1').messages.at(-1)?.providerRetryCount).toBe(1)
        }
        subject.ingestCanonical('thread-1', canonicalTurn('turn/completed', outcome), 3)
        if (replay) subject.completeReplay('thread-1', 3)
        vi.runAllTimers()
        const alerts = subject.getSnapshot('thread-1').messages.flatMap(
          message => (message.runTimeline ?? []).filter(item => item.kind === 'error')
        )
        expect(alerts).toHaveLength(outcome === 'failed' ? 1 : 0)
      }
    }
  )

  it('clears consecutive reconnect notifications when provider output resumes', () => {
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    const error = { type: 'error', threadId: 'thread-1', turnId: 'turn-1',
      error: { message: 'openai: connection_interrupted' }, willRetry: true } as const
    store.ingestCanonical('thread-1', error, 2)
    store.ingestCanonical('thread-1', error, 3)
    expect(store.getSnapshot('thread-1').messages.at(-1)?.providerRetryCount).toBe(2)
    store.ingestCanonical('thread-1', {
      type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 4,
      item: { type: 'agentMessage', id: 'answer', phase: 'commentary', text: 'Resumed' },
    }, 4)
    expect(store.getSnapshot('thread-1').messages.at(-1)?.providerRetryCount).toBeUndefined()
    expect(store.getSnapshot('thread-1').isProcessing).toBe(true)
  })

  it('keeps retryable errors inside the active turn and terminalizes only on turn/completed', () => {
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'error',
        threadId: 'thread-1',
        turnId: 'turn-1',
        error: { message: 'Retrying provider', code: 'provider_unavailable' },
        willRetry: true,
      },
      2
    )
    expect(store.getSnapshot('thread-1').isProcessing).toBe(true)

    store.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'failed'), 3)
    expect(store.getSnapshot('thread-1')).toMatchObject({
      isProcessing: false,
      lastRunOutcome: 'failed',
    })
  })

  it('uses the same canonical fold for replay and live delivery', () => {
    const live = new ChatTranscriptStore()
    const replay = new ChatTranscriptStore()
    replay.beginReplay('thread-1')
    ingestFlow(live)
    ingestFlow(replay)
    replay.completeReplay('thread-1', flow().length)

    expect(live.getSnapshot('thread-1').messages[1]?.answerRevealOrigin).toBe('immediate')
    expect(replay.getSnapshot('thread-1').messages[1]?.answerRevealOrigin).toBe('immediate')
    const stable = (value: ReturnType<ChatTranscriptStore['getSnapshot']>) =>
      value.messages.map(
        ({
          timestamp: Timestamp,
          thinkingStartTime: ThinkingStartTime,
          answerRevealOrigin: AnswerRevealOrigin,
          ...message
        }) => message
      )
    expect(stable(replay.getSnapshot('thread-1'))).toEqual(stable(live.getSnapshot('thread-1')))
    expect(replay.getSnapshot('thread-1').latestAttentionGlobalSeq).toBe(
      live.getSnapshot('thread-1').latestAttentionGlobalSeq
    )
  })

  it('uses the same runtime-event timeline projector for live and replay sidecars', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-08-28T03:00:00Z'))
    const sidecars: RuntimeEnvelope[] = [
      {
        globalSeq: 2,
        event: parseRuntimeStreamEvent({
          event: 'work_activity',
          run_id: 'turn-1',
          sequence: 1,
          item_id: 'work:reviewing',
          activity_key: 'reviewing_context',
          status: 'completed',
          duration_ms: 12,
          metadata: { item_count: 3 },
        }),
      },
      {
        globalSeq: 3,
        event: parseRuntimeStreamEvent({
          event: 'retrieval',
          run_id: 'turn-1',
          sequence: 2,
          source: 'skill',
          query: 'cash planning',
          items: [
            {
              provenance: {
                provenance_id: 'skill-1',
                source_kind: 'system',
                title: 'financial-modeling',
              },
              score: 0.9,
            },
          ],
        }),
      },
      {
        globalSeq: 4,
        event: parseRuntimeStreamEvent({
          event: 'tool_permission_request',
          run_id: 'turn-1',
          sequence: 3,
          call_id: 'call-1',
          tool_name: 'ledger_write',
          arguments: { amount: 42 },
          reason: 'Approval required.',
        }),
      },
      {
        globalSeq: 5,
        event: parseRuntimeStreamEvent({
          event: 'tool_permission_resolved',
          run_id: 'turn-1',
          sequence: 4,
          call_id: 'call-1',
          tool_name: 'ledger_write',
          decision: 'allow',
          reason: 'Approved.',
        }),
      },
      {
        globalSeq: 6,
        event: parseRuntimeStreamEvent({
          event: 'tool_result',
          run_id: 'turn-1',
          sequence: 5,
          call_id: 'call-2',
          tool_name: 'ledger_recent_spending_read',
          status: 'success',
          outcome: succeededToolOutcome,
          summary: 'Loaded recent spending',
          output: { total: 420, currency: 'HKD' },
          duration_ms: 18,
        }),
      },
      {
        globalSeq: 7,
        event: parseRuntimeStreamEvent({
          event: 'verification',
          run_id: 'turn-1',
          sequence: 6,
          verifier: 'guardian',
          status: 'passed',
          summary: 'All claims supported.',
          graph_hash: 'a'.repeat(64),
          issues: [],
          checked_claim_count: 1,
          checked_mention_count: 1,
          checked_formula_count: 0,
        }),
      },
    ]

    // The same run-owned row must survive progress, completion, replay and replicas.
    const resultEnvelope = sidecars.pop()!
    for (const [index, checked] of [0, 3, 5].entries()) {
      sidecars.push({
        globalSeq: 7 + index,
        event: parseRuntimeStreamEvent({
          event: 'work_activity', run_id: 'turn-1', sequence: 6 + index,
          item_id: 'work:turn-1:initial:checking-evidence',
          activity_key: 'checking_evidence', status: 'started',
          metadata: { checked_mention_count: checked, total_mention_count: 5 },
        }),
      })
    }
    sidecars.push({ ...resultEnvelope, globalSeq: 10 })

    const live = new ChatTranscriptStore()
    live.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    sidecars.forEach((envelope) => live.ingestSidecarEnvelope('thread-1', envelope))

    const replay = new ChatTranscriptStore()
    replay.beginReplay('thread-1')
    replay.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    sidecars.forEach((envelope) => replay.ingestSidecarEnvelope('thread-1', envelope))
    replay.completeReplay('thread-1', 10)
    vi.runAllTimers()

    expect(replay.getSnapshot('thread-1').messages[0]?.runTimeline).toEqual(
      live.getSnapshot('thread-1').messages[0]?.runTimeline
    )
    const checking = live.getSnapshot('thread-1').messages[0]?.runTimeline?.filter(
      (item) => item.kind === 'work_activity' && item.activityKey === 'checking_evidence'
    )
    expect(checking).toHaveLength(1)
    expect(checking?.[0]).toMatchObject({
      status: 'completed', metadata: { verification_status: 'passed', checked_mention_count: 1 },
    })

  })

  it('does not revive a terminal turn from a duplicated user item at the replay tail', () => {
    store.beginReplay('thread-1')
    ingestFlow(store)
    store.ingestCanonical(
      'thread-1',
      {
        type: 'item/started',
        threadId: 'thread-1',
        turnId: 'turn-1',
        startedAtMs: 5,
        item: {
          type: 'userMessage',
          id: 'legacy-duplicate-user-1',
          clientId: null,
          content: [{ type: 'text', text: 'Question' }],
        },
      },
      9
    )

    store.completeReplay('thread-1', 9)

    expect(store.getSnapshot('thread-1')).toMatchObject({
      historyReady: true,
      isProcessing: false,
      activeRunId: null,
    })
    expect(
      store
        .getSnapshot('thread-1')
        .messages.some(
          (message) => message.role === 'strategist' && message.content === 'Final answer'
        )
    ).toBe(true)
  })

  it('does not confuse the historical tip with an active turn', () => {
    store.beginReplay('thread-1')
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.completeReplay('thread-1', 1)
    expect(store.getSnapshot('thread-1').isProcessing).toBe(false)

    store.applySessionState('thread-1', {
      active_tip_turn_id: 'turn-1',
      active_turn_id: null,
      feedback_votes: {},
      interactions: [],
    })

    expect(store.getSnapshot('thread-1')).toMatchObject({
      isProcessing: false,
      activeRunId: null,
    })
    expect(store.getSnapshot('thread-1').messages).toEqual([
      expect.objectContaining({
        role: 'strategist',
        interactionId: 'turn-1',
        isLoading: false,
        streamComplete: true,
      }),
    ])
  })

  it('restores only a genuinely active turn from authoritative session state', () => {
    store.beginReplay('thread-1')
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.applySessionState('thread-1', {
      active_tip_turn_id: 'turn-1',
      active_turn_id: 'turn-1',
      feedback_votes: {},
      interactions: [],
    })
    store.completeReplay('thread-1', 1)

    expect(store.getSnapshot('thread-1')).toMatchObject({
      isProcessing: true,
      activeRunId: 'turn-1',
    })
    expect(
      store
        .getSnapshot('thread-1')
        .messages.filter(
          (message) => message.role === 'strategist' && message.interactionId === 'turn-1'
        )
    ).toEqual([
      expect.objectContaining({
        isLoading: true,
        streamComplete: false,
        thinkingStartTime: 1000,
      }),
    ])
  })

  it('imports an active follower replica without duplicating its Working row', () => {
    const owner = new ChatTranscriptStore()
    owner.beginReplay('thread-1')
    owner.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    owner.applySessionState('thread-1', { active_turn_id: 'turn-1' })
    owner.completeReplay('thread-1', 1)
    store.importReplica('thread-1', owner.exportReplica('thread-1'))

    expect(store.getSnapshot('thread-1')).toMatchObject({
      isProcessing: true,
      activeRunId: 'turn-1',
    })
    expect(
      store
        .getSnapshot('thread-1')
        .messages.filter(
          (message) => message.role === 'strategist' && message.interactionId === 'turn-1'
        )
    ).toHaveLength(1)
  })

  it('folds each durable sequence only once during replay', () => {
    store.beginReplay('thread-1')
    ingestFlow(store)
    ingestFlow(store)
    store.completeReplay('thread-1', flow().length)

    expect(
      store.getSnapshot('thread-1').messages.filter((message) => message.role === 'user')
    ).toHaveLength(1)
    expect(
      store.getSnapshot('thread-1').messages.filter((message) => message.role === 'strategist')
    ).toHaveLength(1)
    expect(store.exportReplica('thread-1').replaySeq).toBe(flow().length)
  })

  it('ignores a replica already represented by the resident transcript', () => {
    const owner = new ChatTranscriptStore()
    owner.beginReplay('thread-1')
    ingestFlow(owner)
    owner.completeReplay('thread-1', flow().length)
    const replica = owner.exportReplica('thread-1')
    store.importReplica('thread-1', replica)
    const residentMessages = store.getSnapshot('thread-1').messages
    const emittedHistoryStates: boolean[] = []
    const unsubscribe = store.subscribe(() => {
      emittedHistoryStates.push(store.getSnapshot('thread-1').historyReady)
    })

    store.importReplica('thread-1', replica)
    unsubscribe()

    expect(store.getSnapshot('thread-1').messages).toEqual(residentMessages)
    expect(emittedHistoryStates).toEqual([])
  })

  it('does not project a duplicated live durable sequence', () => {
    const started = canonicalTurn('turn/started', 'inProgress')
    store.ingestCanonical('thread-1', started, 1)
    store.ingestCanonical('thread-1', structuredClone(started), 1)

    expect(store.exportReplica('thread-1').replaySeq).toBe(1)
    expect(
      store.getSnapshot('thread-1').messages.filter((message) => message.role === 'strategist')
    ).toHaveLength(1)
  })
})


describe('ChatTranscriptStore scoped publication', () => {
  it('detaches the old session on route changes and keeps later subscriptions independent', () => {
    store.reset('thread-1')
    store.reset('thread-2')
    const selected = vi.fn()
    const detachFirst = store.subscribeSession('thread-1', selected)
    store.failReplay('thread-1', 'First error')
    expect(selected).toHaveBeenCalledTimes(1)
    detachFirst()
    const detachSecond = store.subscribeSession('thread-2', selected)
    store.failReplay('thread-1', 'Background error')
    expect(selected).toHaveBeenCalledTimes(1)
    store.failReplay('thread-2', 'Selected error')
    expect(selected).toHaveBeenCalledTimes(2)
    detachSecond()
    const later = vi.fn()
    const detachLater = store.subscribeSession('thread-1', later)
    detachFirst() // A repeated stale cleanup cannot detach a newer registration.
    store.failReplay('thread-1', 'Returned session error')
    expect(later).toHaveBeenCalledTimes(1)
    expect(selected).toHaveBeenCalledTimes(2)
    detachLater()
  })

  it('does not wake message or activity subscribers for private reasoning', () => {
    vi.useFakeTimers()
    store.reset('thread-1')
    store.reset('thread-2')
    ingestFlow(store, flow().slice(0, 4))
    const global = vi.fn()
    const selected = vi.fn()
    const unrelated = vi.fn()
    const activity = vi.fn()
    const subscriptions = [
      store.subscribe(global),
      store.subscribeSession('thread-1', selected),
      store.subscribeSession('thread-2', unrelated),
      store.subscribeSessionActivity(activity),
    ]
    for (let index = 0; index < 20; index++) {
      vi.advanceTimersByTime(40)
      store.ingestCanonical('thread-1', { ...flow()[3], delta: 'x' } as CanonicalChatNotification, index + 5)
    }
    expect(global).not.toHaveBeenCalled()
    expect(selected).not.toHaveBeenCalled()
    expect(unrelated).not.toHaveBeenCalled()
    expect(activity).not.toHaveBeenCalled()
    expect(store.getSnapshot('thread-1').messages.at(-1)).not.toHaveProperty('reasoningText')
    subscriptions.forEach((unsubscribe) => unsubscribe())
    store.clearAll()
  })

  it('retains snapshot identity for unchanged fields and leaves global observation available', () => {
    store.failReplay('thread-1', 'Retry required')
    const before = store.getSnapshot('thread-1')
    const global = vi.fn()
    const selected = vi.fn()
    const activity = vi.fn()
    store.subscribe(global)
    store.subscribeSession('thread-1', selected)
    store.subscribeSessionActivity(activity)
    store.failReplay('thread-1', 'Retry required')
    expect(store.getSnapshot('thread-1')).toBe(before)
    expect(global).toHaveBeenCalledTimes(1)
    expect(selected).not.toHaveBeenCalled()
    expect(activity).not.toHaveBeenCalled()
    store.failReplay('thread-1', 'Another error')
    expect(selected).toHaveBeenCalledTimes(1)
    expect(activity).not.toHaveBeenCalled()
  })

  it('publishes background terminal, replay readiness, replica, eviction and logout activity', () => {
    const target = new ChatTranscriptStore({ maxSessions: 1 })
    const activity = vi.fn()
    const firstSession = vi.fn()
    const secondSession = vi.fn()
    target.subscribeSessionActivity(activity)
    target.subscribeSession('thread-1', firstSession)
    target.subscribeSession('thread-2', secondSession)
    target.beginReplay('thread-1')
    expect(activity).toHaveBeenCalledTimes(1)
    target.completeReplay('thread-1', 0)
    expect(activity).toHaveBeenCalledTimes(2)
    target.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    expect(activity).toHaveBeenCalledTimes(3)
    target.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'completed'), 2)
    expect(activity).toHaveBeenCalledTimes(4)
    expect(target.getSnapshot('thread-1').lastRunOutcome).toBe('completed')
    const source = new ChatTranscriptStore()
    source.beginReplay('thread-2')
    source.completeReplay('thread-2', 0)
    const replica = source.exportReplica('thread-2')
    source.clearAll()
    const beforeEviction = firstSession.mock.calls.length
    target.importReplica('thread-2', replica)
    expect(target.getSnapshot('thread-1').historyReady).toBe(false)
    expect(target.getSnapshot('thread-2').historyReady).toBe(true)
    expect(firstSession).toHaveBeenCalledTimes(beforeEviction + 1)
    expect(secondSession).toHaveBeenCalledTimes(1)
    expect(activity).toHaveBeenCalledTimes(5)
    target.clearAll()
    expect(secondSession).toHaveBeenCalledTimes(2)
    expect(activity).toHaveBeenCalledTimes(6)
    target.clearAll()
    expect(secondSession).toHaveBeenCalledTimes(2)
    expect(activity).toHaveBeenCalledTimes(6)
  })

  it('keeps session publications at the existing global boundary during replay and checkpoint reentry', () => {
    vi.useFakeTimers()
    const globalSnapshots: unknown[] = []
    const selectedSnapshots: unknown[] = []
    let last: ReturnType<ChatTranscriptStore['getSnapshot']> | undefined
    store.subscribe(() => {
      const snapshot = store.getSnapshot('thread-1')
      if (snapshot !== last) {
        last = snapshot
        globalSnapshots.push({ at: Date.now(), snapshot: structuredClone(snapshot) })
      }
    })
    store.subscribeSession('thread-1', () => {
      selectedSnapshots.push({
        at: Date.now(),
        snapshot: structuredClone(store.getSnapshot('thread-1')),
      })
    })
    store.beginReplay('thread-1')
    ingestFlow(store, flow().slice(0, 6))
    store.completeReplay('thread-1', 6)
    const stopCheckpoint = store.subscribe(() => store.exportReplica('thread-1'))
    store.ingestCanonical('thread-1', { ...flow()[5], delta: ' tail' } as CanonicalChatNotification, 7)
    store.exportReplica('thread-1')
    stopCheckpoint()
    store.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'completed'), 8)
    vi.runAllTimers()
    expect(selectedSnapshots).toEqual(globalSnapshots)
    store.clearAll()
  })
})

describe('isolated cooperative history replay', () => {
  const longFlow = () => [
    ...flow().slice(0, 5),
    ...Array.from(
      { length: 1000 },
      () => ({ ...flow()[5], delta: 'x' }) as CanonicalChatNotification
    ),
    ...flow().slice(6),
  ]

  it('yields to input without publishing partial messages and matches synchronous projection', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-13T00:00:00Z'))
    const reference = new ChatTranscriptStore()
    for (const target of [store, reference]) {
      target.beginReplay('thread-1')
      ingestFlow(target, longFlow())
    }
    reference.completeReplay('thread-1', 1007)
    const before = store.getSnapshot('thread-1')
    const changed = vi.fn()
    store.subscribe(changed)
    let inputRan = false
    setTimeout(() => {
      inputRan = true
      expect(store.getSnapshot('thread-1')).toBe(before)
      expect(store.exportReplica('thread-1').historyReady).toBe(false)
      expect(changed).not.toHaveBeenCalled()
    }, 0)
    const pending = store.completeReplayAsync('thread-1', 1007)
    expect(store.getSnapshot('thread-1')).toBe(before)
    await vi.runAllTimersAsync()
    expect(await pending).toBe(true)
    expect(inputRan).toBe(true)
    expect(changed).toHaveBeenCalledTimes(1)
    const { materializationId: _left, ...actual } = store.exportReplica('thread-1')
    const { materializationId: _right, ...expected } = reference.exportReplica('thread-1')
    expect(actual).toEqual(expected)
  })

  it.each(['reset', 'clear', 'epoch'] as const)(
    'discards a superseded staged replay: %s',
    async (action) => {
      vi.useFakeTimers()
      store.beginReplay('thread-1')
      ingestFlow(store, longFlow())
      let current = true
      const reportProgress = vi.fn()
      const pending = store.completeReplayAsync('thread-1', 1007, () => current, reportProgress)
      if (action === 'reset') store.reset('thread-1')
      else if (action === 'clear') store.clearAll()
      else current = false
      const snapshot = store.getSnapshot('thread-1')
      await vi.runAllTimersAsync()
      expect(await pending).toBe(false)
      expect(reportProgress).not.toHaveBeenCalled()
      expect(store.getSnapshot('thread-1')).toBe(snapshot)
    }
  )

  it('rebinds an unfinished turn so subsequent live deltas update the committed store', async () => {
    vi.useFakeTimers()
    store.beginReplay('thread-1')
    ingestFlow(store, flow().slice(0, 6))
    store.applySessionState('thread-1', {
      thread_id: 'thread-1',
      active_tip_turn_id: 'turn-1',
      active_turn_id: 'turn-1',
      interactions: [],
      feedback_votes: {},
    })
    expect(await store.completeReplayAsync('thread-1', 6)).toBe(true)
    store.ingestCanonical(
      'thread-1',
      { ...flow()[5], delta: ' continued' } as CanonicalChatNotification,
      7
    )
    await vi.runAllTimersAsync()
    expect(
      store
        .getSnapshot('thread-1')
        .messages.some((message) => message.content.includes('continued'))
    ).toBe(true)
  })
})


it.each(historyParityCases)('matches the full transcript for backend-compacted history: $name', (example) => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-10-13T00:00:00Z'))
  const snapshots = [example.full, example.compact].map((frames) => {
    const target = new ChatTranscriptStore()
    target.beginReplay('thread')
    for (const frame of frames) {
      target.ingestCanonical('thread', { type: frame.method, ...frame.params } as CanonicalChatNotification, frame.seq)
    }
    target.completeReplay('thread', frames.at(-1)!.seq)
    return target.getSnapshot('thread')
  })
  expect(snapshots[1]).toEqual(snapshots[0])
  expect(snapshots[1].historyReady).toBe(true)
})

it('projects scheduling on start and complete tool details without a result sidecar', () => {
  vi.useFakeTimers()
  const owner = new ChatTranscriptStore()
  const executionGroup = {id:'parallel-1', mode:'parallel' as const,index:0,size:2}
  const item = {type:'dynamicToolCall' as const,id:'native-1',callId:'exec-1',startedAtMs:12345,namespace:null,tool:'analysis_exec',arguments:{values:[{key:'total',expression:'1 + 2'}]},status:'inProgress' as const,contentItems:null,success:null,durationMs:null,executionGroup}
  owner.ingestCanonical('thread-1',canonicalTurn('turn/started','inProgress'),1)
  owner.ingestCanonical('thread-1',{type:'item/started',threadId:'thread-1',turnId:'turn-1',startedAtMs:2,item},2)
  vi.runAllTimers()
  expect(owner.getSnapshot('thread-1').messages[0]?.runTimeline?.[0]).toMatchObject({executionGroup,details:{startedAtMs:12345,arguments:item.arguments}})
  owner.ingestCanonical('thread-1',{type:'item/completed',threadId:'thread-1',turnId:'turn-1',completedAtMs:3,item:{...item,status:'completed',success:true,output:{status:'succeeded',values:[{key:'total',value:'3'}]},summary:'Done'}},3)
  vi.runAllTimers()
  const timeline = owner.getSnapshot('thread-1').messages[0]?.runTimeline
  expect(timeline).toHaveLength(1)
  expect(timeline?.[0]).toMatchObject({executionGroup,details:{status:'success',arguments:item.arguments,output:{values:[{value:'3'}]}}})
  owner.clearAll()
})
