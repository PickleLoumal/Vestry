import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { describe, expect, it } from 'vitest'
import { chatPageActions, chatPageReducer } from '../chatPageReducer'
import type {
  ChatMessage,
  ProposalGroupView,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from '../types'

const buildUserMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 1,
  role: 'user',
  content: 'How is my runway?',
  timestamp: '10:00:00',
  ...overrides,
})

const buildStrategistMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 2,
  role: 'strategist',
  content: '',
  timestamp: '10:00:01',
  isLoading: true,
  streamComplete: false,
  thinkingSteps: [],
  thinkingStartTime: 123,
  runTimeline: [],
  document: null,
  attribution: null,
  artifacts: [],
  proposalGroups: [],
  toolPermissions: [],
  usage: null,
  durationMs: null,
  ...overrides,
})

const buildToolPermission = (
  overrides: Partial<ToolPermissionState> = {}
): ToolPermissionState => ({
  callId: 'call-1',
  toolName: 'propose_transaction',
  arguments: { amount: 88.2 },
  decision: 'ask',
  status: 'pending',
  reason: 'Approval required.',
  matchedRule: 'requires-user-interaction',
  ...overrides,
})

const buildProposalGroup = (overrides: Partial<ProposalGroupView> = {}): ProposalGroupView => ({
  group_id: 'pg-1',
  kind: 'transaction_batch',
  status: 'proposed',
  title: 'Categorize 3 transactions',
  summary: 'Three transactions ready to book.',
  version: 1,
  created_at: '2026-03-28T10:00:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'item-1',
      display_order: 0,
      action_type: 'create_transaction',
      status: 'proposed',
      execution_result: null,
      current_revision: {
        revision_id: 'rev-1',
        supersedes_revision_id: null,
        summary: 'Coffee — Dining',
        details: {},
        impact_snapshot: {},
        payload: {},
        status: 'proposed',
        created_at: '2026-03-28T10:00:00Z',
      },
    },
  ],
  ...overrides,
})

describe('chatPageReducer', () => {
  it('keeps first-seen timeline order and completes a tool in its original slot', () => {
    const commentary: RunTimelineItem = {
      kind: 'commentary',
      itemId: 'message-1',
      phase: 'commentary',
      text: 'Checking the ledger.',
      completedAtMs: null,
    }
    const running: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-1',
      toolName: 'ledger_read',
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Calling Ledger Read',
        metadata: { arguments: { account_id: 'cash' } },
      },
    }
    const completed: RunTimelineItem = {
      ...running,
      step: {
        ...running.step,
        action: 'Finished Ledger Read',
        metadata: { status: 'success', summary: 'Ledger loaded.' },
      },
    }

    let state = [buildStrategistMessage()]
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, commentary))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, running))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, completed))

    expect(state[0]?.runTimeline).toMatchObject([
      commentary,
      {
        kind: 'tool',
        callId: 'call-1',
        step: {
          action: 'Finished Ledger Read',
          metadata: {
            arguments: { account_id: 'cash' },
            status: 'success',
            summary: 'Ledger loaded.',
          },
        },
      },
    ])
  })

  it('settles a start delivered after the turn ends and accepts the eventual receipt', () => {
    const message = buildStrategistMessage()
    const start: Extract<RunTimelineItem, { kind: 'tool' }> = {
      kind: 'tool', callId: 'query', toolName: 'vql_query',
      step: { type: 'log', agent: 'orchestrator', action: 'Reading expenses' },
      details: { status: 'inProgress' },
    }
    let state = chatPageReducer([message], chatPageActions.markStreamComplete(message.id))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(message.id, start))
    expect(state[0].runTimeline).toMatchObject([{ callId: 'query', details: { status: 'unknown' } }])
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(message.id, {
      ...start, details: { status: 'success', output: { rows: [] } },
    }))
    expect(state[0].runTimeline).toMatchObject([{ callId: 'query', details: { status: 'success', output: { rows: [] } } }])
  })

  it('ends unfinished context work on Stop and preserves observed results', () => {
    const message = buildStrategistMessage()
    const timeline: RunTimelineItem[] = [
      { kind: 'work_activity', itemId: 'assembly', activityKey: 'assembling_context', status: 'started', metadata: {} },
      { kind: 'context_compaction', itemId: 'compact', status: 'started', source: 'automatic' },
      { kind: 'context_compaction', itemId: 'earlier', status: 'failed', source: 'automatic' },
    ]
    const state = chatPageReducer([{ ...message, runTimeline: timeline }],
      chatPageActions.markStreamComplete(message.id, 'interrupted'))
    expect(state[0].runTimeline).toEqual([timeline[2]])
  })

  it('keeps an interactive card anchored and preserves request arguments on resolution', () => {
    const pending = buildToolPermission()
    const resolved = buildToolPermission({ arguments: {}, decision: 'allow', status: 'allowed' })
    let state = [buildStrategistMessage()]

    state = chatPageReducer(state, chatPageActions.upsertToolPermission(2, pending))
    state = chatPageReducer(state, chatPageActions.upsertToolPermission(2, resolved))

    expect(state[0]?.toolPermissions).toEqual([
      expect.objectContaining({
        callId: 'call-1',
        arguments: { amount: 88.2 },
        decision: 'allow',
        status: 'allowed',
      }),
    ])
  })

  it('removes unresolved interactions when their owning turn becomes terminal', () => {
    const pendingQuestion = buildToolPermission({
      callId: 'call-question',
      toolName: 'ask_user_question',
    })
    const resolvedPermission = buildToolPermission({
      callId: 'call-resolved',
      decision: 'allow',
      status: 'allowed',
    })
    const message = buildStrategistMessage({
      toolPermissions: [pendingQuestion, resolvedPermission],
      runTimeline: [
        { kind: 'ask_question', callId: pendingQuestion.callId, permission: pendingQuestion },
        {
          kind: 'permission',
          callId: resolvedPermission.callId,
          permission: resolvedPermission,
        },
      ],
    })

    const state = chatPageReducer([message], chatPageActions.markStreamComplete(message.id))

    expect(state[0]?.toolPermissions).toEqual([resolvedPermission])
    expect(state[0]?.runTimeline).toEqual([
      {
        kind: 'permission',
        callId: resolvedPermission.callId,
        permission: resolvedPermission,
      },
    ])
  })

  it('handles transcript lifecycle actions without changing unrelated rows', () => {
    const user = buildUserMessage()
    const loading = buildStrategistMessage()

    let state = chatPageReducer([], chatPageActions.appendUserMessage(user))
    state = chatPageReducer(state, chatPageActions.appendLoadingMessage(loading))
    expect(state).toEqual([user, loading])

    state = chatPageReducer(state, chatPageActions.removeLoadingMessage(2))
    expect(state).toEqual([user])
    expect(chatPageReducer(state, chatPageActions.clearConversation())).toEqual([])
    expect(chatPageReducer([], chatPageActions.replaceHistory([user]))).toEqual([user])
  })

  it('sets a typed attributed answer as the sole answer contract', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.')
    const state = chatPageReducer(
      [buildStrategistMessage()],
      chatPageActions.setAttributedAnswer(
        2,
        'answer-1',
        'live',
        answer.document,
        answer.attribution
      )
    )

    expect(state[0]).toMatchObject({
      answerItemId: 'answer-1',
      content: 'Runway is 11 months.',
      document: answer.document,
      attribution: answer.attribution,
    })
  })

  it('upgrades the same answer item from preview text to the canonical document', () => {
    const answer = attributedAnswerFixture('Runway is HKD 90,666.71 / HKD 33,752.08.')
    const streamedMarkdown = 'Runway is [value:v61] / [value:v165].'
    const state = chatPageReducer(
      [buildStrategistMessage({ answerItemId: 'answer-1', content: streamedMarkdown })],
      chatPageActions.setAttributedAnswer(
        2,
        'answer-1',
        'live',
        answer.document,
        answer.attribution
      )
    )

    expect(state[0]).toMatchObject({
      answerItemId: 'answer-1',
      answerRevealOrigin: 'live',
      content: answer.document.plain_text,
      document: answer.document,
      attribution: answer.attribution,
    })
  })

  it('does not resurrect live reveal on a settled answer', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.')
    let state = [
      buildStrategistMessage({
        streamComplete: true,
        isLoading: false,
        answerItemId: 'answer-1',
        answerRevealOrigin: 'immediate',
      }),
    ]
    state = chatPageReducer(
      state,
      chatPageActions.setAttributedAnswer(
        2,
        'answer-1',
        'live',
        answer.document,
        answer.attribution
      )
    )
    expect(state[0]).toMatchObject({
      streamComplete: true,
      answerRevealOrigin: 'immediate',
      answerItemId: 'answer-1',
    })
  })

  it('starts a replacement answer item without retaining the previous item attribution', () => {
    const answer = attributedAnswerFixture('First canonical answer.')
    const state = chatPageReducer(
      [
        buildStrategistMessage({
          answerItemId: 'answer-1',
          content: answer.document.plain_text,
          document: answer.document,
          attribution: answer.attribution,
        }),
      ],
      chatPageActions.setCanonicalAssistantItem(2, 'answer-2', '', 'live')
    )

    expect(state[0]).toMatchObject({
      answerItemId: 'answer-2',
      content: '',
      document: null,
      attribution: null,
    })
  })

  it('preserves the already validated document and attribution objects', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.')
    const state = chatPageReducer(
      [buildStrategistMessage()],
      chatPageActions.setAttributedAnswer(2, 'answer-1', 'live', answer.document, answer.attribution)
    )
    expect(state[0].document).toBe(answer.document)
    expect(state[0].attribution).toBe(answer.attribution)
  })

  it('settles errors and running tools without hiding an existing answer', () => {
    const running: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-1',
      toolName: 'ledger_read',
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Calling ledger read',
        metadata: { status: 'running' },
      },
    }
    const answer = attributedAnswerFixture()
    let state = [
      buildStrategistMessage({
        answerItemId: 'answer-1',
        content: answer.document.plain_text,
        runTimeline: [running],
        document: answer.document,
        attribution: answer.attribution,
      }),
    ]

    state = chatPageReducer(state, chatPageActions.commitAssistantError(2, 'Provider failed'))
    expect(state[0]).toMatchObject({
      isLoading: false,
      answerItemId: 'answer-1',
      content: answer.document.plain_text,
      document: answer.document,
      attribution: answer.attribution,
      runTimeline: expect.arrayContaining([
        expect.objectContaining({
          kind: 'tool',
          step: expect.objectContaining({ metadata: expect.objectContaining({ status: 'unknown' }) }),
        }),
        expect.objectContaining({ kind: 'error', message: 'Provider failed' }),
      ]),
    })

    state = chatPageReducer(state, chatPageActions.markStreamComplete(2))
    expect(state[0]).toMatchObject({
      isLoading: false,
      streamComplete: true,
      answerRevealOrigin: 'immediate',
    })
  })

  it('appends thinking and reasoning through their public actions', () => {
    const chunk: ThinkingTimelineEvent = {
      type: 'log',
      agent: 'orchestrator',
      action: 'Planning',
    }
    let state = [buildStrategistMessage()]
    state = chatPageReducer(state, chatPageActions.appendThinkingChunks(2, [chunk]))

    expect(state[0]).toMatchObject({ thinkingSteps: [chunk] })
  })

  it('merges session feedback only onto the answer row and respects an optimistic pending vote', () => {
    const user = buildUserMessage({ interactionId: 'run-1' })
    const strategist = buildStrategistMessage({
      interactionId: 'run-1',
      isLoading: false,
      feedback: null,
      feedbackPending: false,
    })
    const state = [user, strategist]

    const merged = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-1': 'up' },
        proposalGroups: {},
      })
    )
    expect(merged[0]).toBe(user)
    expect(merged[1]).toMatchObject({ feedback: 'up' })

    const optimistic = [
      buildStrategistMessage({
        interactionId: 'run-1',
        feedback: 'down',
        feedbackPending: true,
      }),
    ]
    expect(
      chatPageReducer(
        optimistic,
        chatPageActions.mergeSessionState({
          feedbackVotes: { 'run-1': 'up' },
          proposalGroups: {},
        })
      )
    ).toBe(optimistic)
  })

  it('upserts hydrated proposal groups and their anchored timeline row', () => {
    const group = buildProposalGroup()
    const state = [
      buildStrategistMessage({
        interactionId: 'run-1',
        proposalGroups: [],
        runTimeline: [{ kind: 'proposal', groupId: group.group_id, proposalGroup: group }],
      }),
    ]
    const updated = buildProposalGroup({ version: 2, status: 'approved' })
    const next = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: {},
        proposalGroups: { 'run-1': [updated] },
      })
    )

    expect(next[0]?.proposalGroups).toEqual([updated])
    expect(next[0]?.runTimeline).toMatchObject([
      {
        kind: 'proposal',
        groupId: 'pg-1',
        proposalGroup: { version: 2, status: 'approved' },
      },
    ])
  })
})
