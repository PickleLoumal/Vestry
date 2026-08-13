import type { RuntimeEnvelope } from '@/shared/api/streaming'
import type { CanonicalChatNotification, ChatTurnWire } from '@/shared/api/ws'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '../chatTranscriptStore'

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
): CanonicalChatNotification => ({ type, threadId: 'thread-1', turn: turn('turn-1', status) })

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
    item: { type: 'agentMessage', id: 'answer-1', text: '', phase: null },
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
    item: { type: 'agentMessage', id: 'answer-1', text: 'Final answer', phase: null },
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
  it('stages steer immediately and reconciles or removes the exact client item', () => {
    store.startLocalTurn('thread-1', { requestId: 'start-client', query: 'Question' })
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)

    store.stageLocalSteer(
      'thread-1',
      { requestId: 'steer-client', query: 'Change direction' },
      'turn-1'
    )
    expect(store.getSnapshot('thread-1').messages.map((message) => message.content)).toEqual([
      'Question',
      'Change direction',
      '',
    ])

    store.ingestCanonical(
      'thread-1',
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
      2
    )
    expect(
      store
        .getSnapshot('thread-1')
        .messages.filter((message) => message.clientUserMessageId === 'steer-client')
    ).toHaveLength(1)

    store.stageLocalSteer(
      'thread-1',
      { requestId: 'rejected-client', query: 'Rejected direction' },
      'turn-1'
    )
    store.rejectLocalSteer('thread-1', 'rejected-client')
    expect(
      store
        .getSnapshot('thread-1')
        .messages.some((message) => message.clientUserMessageId === 'rejected-client')
    ).toBe(false)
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
      reasoningText: 'Partial reasoning',
      thinkingStartTime: 1000,
      durationMs: 1000,
      streamComplete: true,
    })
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
        item: { type: 'reasoning', id: 'reason-order', summary: [], content: ['Reasoning'] },
      },
      3
    )
    vi.runAllTimers()

    expect(
      store.getSnapshot('thread-1').messages[0]?.runTimeline?.map((item) => item.itemId)
    ).toEqual(['work:reviewing', 'work:starting', 'reason-order'])
  })

  it('hydrates a live proposal card from the tool result sidecar', () => {
    store.ingestCanonical('thread-1', canonicalTurn('turn/started', 'inProgress'), 1)
    store.ingestSidecarEnvelope('thread-1', {
      globalSeq: 1,
      event: {
        event: 'tool_result',
        run_id: 'turn-1',
        sequence: 1,
        call_id: 'call-reconcile',
        tool_name: 'propose_account_reconciliation',
        status: 'success',
        summary: 'Prepared account reconciliation proposal',
        output: {
          proposal_group: {
            group_id: 'grp-reconcile',
            kind: 'account_reconciliation',
            status: 'pending',
            title: 'Account reconciliation ready',
            summary: '',
            version: 1,
            items: [
              {
                item_id: 'item-reconcile',
                display_order: 1,
                action_type: 'reconcile_account_balance',
                status: 'pending',
                execution_result: null,
                current_revision: {
                  revision_id: 'revision-reconcile',
                  summary: 'Reconcile Daily account',
                  details: {},
                  impact_snapshot: {},
                  payload: {},
                  status: 'pending',
                },
              },
            ],
          },
        },
        artifacts: [],
        source: 'orchestrator',
      },
    })

    expect(store.getSnapshot('thread-1').messages[0]?.proposalGroups).toMatchObject([
      { group_id: 'grp-reconcile', kind: 'account_reconciliation' },
    ])
  })

  it('keeps partial reasoning inactive after interruption without inventing item completion', () => {
    ingestFlow(store, flow().slice(0, 4))
    store.ingestCanonical('thread-1', canonicalTurn('turn/completed', 'interrupted'), 5)

    const snapshot = store.getSnapshot('thread-1')
    const strategist = snapshot.messages.find((message) => message.role === 'strategist')
    expect(snapshot).toMatchObject({ isProcessing: false, lastRunOutcome: 'interrupted' })
    expect(strategist?.reasoningText).toBe('Partial reasoning')
    expect(strategist?.runTimeline).toContainEqual(
      expect.objectContaining({ kind: 'thinking', itemId: 'reason-1', completedAtMs: null })
    )
    expect(JSON.stringify(snapshot)).not.toMatch(/cancelled/)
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

    const stable = (value: ReturnType<ChatTranscriptStore['getSnapshot']>) =>
      value.messages.map(
        ({ timestamp: Timestamp, thinkingStartTime: ThinkingStartTime, ...message }) => message
      )
    expect(stable(replay.getSnapshot('thread-1'))).toEqual(stable(live.getSnapshot('thread-1')))
    expect(replay.getSnapshot('thread-1').latestAttentionGlobalSeq).toBe(
      live.getSnapshot('thread-1').latestAttentionGlobalSeq
    )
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
    store.importReplica('thread-1', {
      historyReady: true,
      replaySeq: 1,
      frames: [
        {
          kind: 'canonical',
          notification: canonicalTurn('turn/started', 'inProgress'),
          globalSeq: 1,
        },
      ],
      sessionState: {
        active_tip_turn_id: 'turn-1',
        active_turn_id: 'turn-1',
        feedback_votes: {},
        interactions: [],
      },
    })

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
})
