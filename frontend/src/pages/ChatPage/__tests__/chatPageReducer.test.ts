import type { ArtifactPayload, UsageSummary } from '@/shared/api/streaming'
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

const artifact = (id = 'artifact-1'): ArtifactPayload => ({
  artifact_id: id,
  kind: 'table',
  title: 'Runway inputs',
  mime_type: 'application/json',
  data: { rows: [] },
  source_ids: [],
  metadata: {},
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
      chatPageActions.setAttributedAnswer(2, answer.document, answer.attribution)
    )

    expect(state[0]).toMatchObject({
      content: 'Runway is 11 months.',
      document: answer.document,
      attribution: answer.attribution,
    })
  })

  it('commits the terminal attributed answer and merges terminal artifacts by identity', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.')
    const usage: UsageSummary = {
      input_tokens: 10,
      cached_input_tokens: 2,
      output_tokens: 20,
      reasoning_tokens: 30,
    }
    const state = chatPageReducer(
      [
        buildStrategistMessage({
          artifacts: [artifact('artifact-existing')],
          reasoningText: 'Checked the ledger.',
        }),
      ],
      chatPageActions.commitAssistantDone({
        messageId: 2,
        interactionId: 'run-1',
        document: answer.document,
        attribution: answer.attribution,
        artifacts: [artifact('artifact-existing'), artifact('artifact-new')],
        proposalGroups: [],
        usage,
        durationMs: 420,
        providerModel: 'grok-4.3-latest',
        timestamp: '10:00:02',
        ref: 'RUN-RUN1',
      })
    )

    expect(state[0]).toMatchObject({
      role: 'strategist',
      isLoading: false,
      content: 'Runway is 11 months.',
      document: answer.document,
      attribution: answer.attribution,
      artifacts: [
        expect.objectContaining({ artifact_id: 'artifact-existing' }),
        expect.objectContaining({ artifact_id: 'artifact-new' }),
      ],
      usage,
      durationMs: 420,
      providerModel: 'grok-4.3-latest',
      reasoningText: 'Checked the ledger.',
      interactionId: 'run-1',
      ref: 'RUN-RUN1',
    })
  })

  it('fails closed on an invalid attributed answer pair', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.')
    expect(() =>
      chatPageReducer(
        [buildStrategistMessage()],
        chatPageActions.setAttributedAnswer(2, answer.document, {
          ...answer.attribution,
          document_id: 'different-document',
        })
      )
    ).toThrow()
  })

  it('settles errors and running tools without retaining a typed terminal answer', () => {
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
        runTimeline: [running],
        document: answer.document,
        attribution: answer.attribution,
      }),
    ]

    state = chatPageReducer(state, chatPageActions.commitAssistantError(2, 'Provider failed'))
    expect(state[0]).toMatchObject({
      isLoading: false,
      content: 'Error: Provider failed',
      document: null,
      attribution: null,
      artifacts: [],
      proposalGroups: [],
      usage: null,
      durationMs: null,
      runTimeline: [
        expect.objectContaining({
          kind: 'tool',
          step: expect.objectContaining({ metadata: expect.objectContaining({ status: 'error' }) }),
        }),
      ],
    })

    state = chatPageReducer(state, chatPageActions.markStreamComplete(2))
    expect(state[0]).toMatchObject({ isLoading: false, streamComplete: true })
  })

  it('appends thinking and reasoning through their public actions', () => {
    const chunk: ThinkingTimelineEvent = {
      type: 'log',
      agent: 'orchestrator',
      action: 'Planning',
    }
    let state = [buildStrategistMessage()]
    state = chatPageReducer(state, chatPageActions.appendThinkingChunks(2, [chunk]))
    state = chatPageReducer(state, chatPageActions.appendReasoningText(2, 'A'))
    state = chatPageReducer(state, chatPageActions.appendReasoningText(2, 'B'))

    expect(state[0]).toMatchObject({ thinkingSteps: [chunk], reasoningText: 'AB' })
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
