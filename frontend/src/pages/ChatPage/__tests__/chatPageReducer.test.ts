import type { AnalysisPart, FactRow, SourceRow, UsageSummary } from '@/shared/api/streaming'
import { describe, expect, it } from 'vitest'
import type {
  ChatMessage,
  ProposalGroupView,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from '../types'

type ReducerModule = {
  chatPageReducer: (state: ChatMessage[], action: unknown) => ChatMessage[]
  chatPageActions: {
    replaceHistory: (history: ChatMessage[]) => unknown
    clearConversation: () => unknown
    appendUserMessage: (message: ChatMessage) => unknown
    appendLoadingMessage: (message: ChatMessage) => unknown
    removeLoadingMessage: (messageId: number) => unknown
    selectFact: (messageId: number, factId: string | null) => unknown
    appendThinkingChunks: (messageId: number, chunks: ThinkingTimelineEvent[]) => unknown
    upsertRunTimelineItem: (messageId: number, item: RunTimelineItem) => unknown
    appendReasoningText: (messageId: number, text: string) => unknown
    upsertFact: (messageId: number, fact: FactRow) => unknown
    upsertSource: (messageId: number, source: SourceRow) => unknown
    upsertToolPermission: (messageId: number, permission: ToolPermissionState) => unknown
    setMessageFeedback: (
      messageId: number,
      feedback: 'up' | 'down' | null,
      pending?: boolean
    ) => unknown
    appendTextPart: (messageId: number, text: string) => unknown
    appendRefPart: (messageId: number, factId: string) => unknown
    commitAssistantDone: (payload: {
      messageId: number
      interactionId: string
      parts: AnalysisPart[] | null
      facts: FactRow[]
      sources: SourceRow[]
      artifacts?: []
      proposalGroups?: []
      verifiedClaims?: []
      usage: UsageSummary | null
      durationMs: number | null
      formulas: Record<string, string>
      formulaFactIds: Record<string, string[]>
      timestamp: string
      ref: string
    }) => unknown
    commitAssistantError: (messageId: number, errorMessage: string) => unknown
    settleRunTimelineTools: (messageId: number, summary: string) => unknown
    markSseComplete: (messageId: number) => unknown
    mergeSessionState: (input: {
      feedbackVotes: Record<string, 'up' | 'down' | null>
      proposalGroups: Record<string, ProposalGroupView[]>
    }) => unknown
  }
}

const loadReducerModule = async (): Promise<ReducerModule> =>
  (await import('../chatPageReducer')) as unknown as ReducerModule

const buildUserMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 1,
  role: 'user',
  content: 'How is my runway?',
  timestamp: '10:00:00',
  ...overrides,
})

const buildLoadingMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 2,
  role: 'strategist',
  content: '',
  timestamp: '10:00:01',
  isLoading: true,
  sseComplete: false,
  thinkingSteps: [],
  thinkingStartTime: 123,
  parts: [],
  facts: [],
  sources: [],
  usage: null,
  durationMs: null,
  formulaFactIds: {},
  selectedFactId: null,
  ...overrides,
})

const buildFact = (overrides: Partial<FactRow> = {}): FactRow => ({
  id: 'fact-1',
  source: 'quant',
  kind: 'metric',
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-28T10:00:00Z',
  fact_scope: 'user_financial',
  ...overrides,
})

const buildSource = (overrides: Partial<SourceRow> = {}): SourceRow => ({
  url: 'https://example.com/runway',
  title: 'Runway report',
  source_type: 'web',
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

const buildUsage = (overrides: Partial<UsageSummary> = {}): UsageSummary => ({
  input_tokens: 10,
  output_tokens: 20,
  reasoning_tokens: 30,
  ...overrides,
})

describe('chatPageReducer', () => {
  it('keeps first-seen run timeline order while a tool result replaces its running call', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const commentary: RunTimelineItem = {
      kind: 'commentary',
      itemId: 'message-1',
      phase: 'commentary',
      text: 'Checking the ledger.',
    }
    const running: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-1',
      toolName: 'ledger_read',
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Calling Ledger Read',
        metadata: {
          arguments: { account_id: 'cash' },
          display: {
            user_facing_name: 'Ledger Read',
            group: 'ledger',
            collapse_kind: 'read',
            result_kind: 'text',
            transparent_wrapper: false,
            render_grouped: false,
            hidden: false,
            state: 'running',
            label: 'Calling Ledger Read',
          },
        },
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

    let state = [buildLoadingMessage()]
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, commentary))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, running))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, completed))

    expect(state[0]?.runTimeline).toMatchObject([
      commentary,
      {
        kind: 'tool',
        callId: 'call-1',
        display: {
          schema_version: 1,
          capability_kind: 'read',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
          state: 'success',
          label: 'Ledger loaded.',
        },
        step: {
          action: 'Finished Ledger Read',
          metadata: {
            arguments: { account_id: 'cash' },
            status: 'success',
            summary: 'Ledger loaded.',
            display: {
              user_facing_name: 'Ledger Read',
              state: 'success',
              label: 'Ledger loaded.',
            },
          },
        },
      },
    ])
  })

  it('keeps an interactive card anchored and preserves its request payload when resolved', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const pending: RunTimelineItem = {
      kind: 'permission',
      callId: 'call-permission',
      permission: buildToolPermission({
        callId: 'call-permission',
        toolName: 'remember',
        arguments: { note: 'Save this.' },
      }),
    }
    const commentary: RunTimelineItem = {
      kind: 'commentary',
      itemId: 'message-after-permission',
      phase: 'commentary',
      text: 'Continuing after approval.',
    }
    const resolved: RunTimelineItem = {
      kind: 'permission',
      callId: 'call-permission',
      permission: buildToolPermission({
        callId: 'call-permission',
        toolName: 'remember',
        arguments: {},
        decision: 'allow',
        status: 'allowed',
        reason: 'Approved.',
      }),
    }

    let state = [buildLoadingMessage()]
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, pending))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, commentary))
    state = chatPageReducer(state, chatPageActions.upsertRunTimelineItem(2, resolved))

    expect(state[0]?.runTimeline).toMatchObject([
      {
        kind: 'permission',
        callId: 'call-permission',
        permission: {
          status: 'allowed',
          arguments: { note: 'Save this.' },
          reason: 'Approved.',
        },
      },
      commentary,
    ])
  })

  it('replaces restored history and clears the conversation', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const restoredHistory = [buildUserMessage({ id: 11, content: 'restored' })]

    const replaced = chatPageReducer(
      [buildUserMessage(), buildLoadingMessage()],
      chatPageActions.replaceHistory(restoredHistory)
    )

    expect(replaced).toEqual(restoredHistory)
    expect(chatPageReducer(replaced, chatPageActions.clearConversation())).toEqual([])
  })

  it('appends user and loading messages and only removes active loading rows', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const userMessage = buildUserMessage()
    const loadingMessage = buildLoadingMessage()

    let state = chatPageReducer([], chatPageActions.appendUserMessage(userMessage))
    state = chatPageReducer(state, chatPageActions.appendLoadingMessage(loadingMessage))

    expect(state).toEqual([userMessage, loadingMessage])

    expect(
      chatPageReducer(
        [userMessage, { ...loadingMessage, isLoading: false }],
        chatPageActions.removeLoadingMessage(loadingMessage.id)
      )
    ).toEqual([userMessage, { ...loadingMessage, isLoading: false }])

    expect(chatPageReducer(state, chatPageActions.removeLoadingMessage(loadingMessage.id))).toEqual(
      [userMessage]
    )
  })

  it('applies streaming deltas to the active strategist message', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const loadingMessage = buildLoadingMessage({
      thinkingSteps: [{ type: 'log', agent: 'quant', action: 'Started' }],
    })
    const fact = buildFact()
    const source = buildSource()
    const permission = buildToolPermission()
    const chunks: ThinkingTimelineEvent[] = [
      { type: 'log', agent: 'quant', action: 'Scanned ledger' },
      { type: 'log', agent: 'scout', action: 'Fetched source' },
    ]

    let state = chatPageReducer(
      [loadingMessage],
      chatPageActions.appendThinkingChunks(loadingMessage.id, chunks)
    )
    state = chatPageReducer(
      state,
      chatPageActions.appendReasoningText(loadingMessage.id, 'thinking...')
    )
    state = chatPageReducer(state, chatPageActions.upsertFact(loadingMessage.id, fact))
    state = chatPageReducer(state, chatPageActions.upsertSource(loadingMessage.id, source))
    state = chatPageReducer(
      state,
      chatPageActions.upsertToolPermission(loadingMessage.id, permission)
    )
    state = chatPageReducer(state, chatPageActions.appendTextPart(loadingMessage.id, 'Runway is '))
    state = chatPageReducer(state, chatPageActions.appendRefPart(loadingMessage.id, fact.id))

    expect(state[0]).toMatchObject({
      thinkingSteps: [
        { type: 'log', agent: 'quant', action: 'Started' },
        { type: 'log', agent: 'quant', action: 'Scanned ledger' },
        { type: 'log', agent: 'scout', action: 'Fetched source' },
      ],
      reasoningText: 'thinking...',
      facts: [fact],
      sources: [source],
      toolPermissions: [permission],
      parts: [
        { type: 'text', text: 'Runway is ' },
        { type: 'ref', fact_id: fact.id },
      ],
    })
  })

  it('re-parses streamed FACT tokens when a partial token completes across deltas', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const loadingMessage = buildLoadingMessage()

    let state = chatPageReducer(
      [loadingMessage],
      chatPageActions.appendTextPart(loadingMessage.id, 'Runway {{FACT:q_')
    )

    expect(state[0]?.parts).toEqual([{ type: 'text', text: 'Runway {{FACT:q_' }])

    state = chatPageReducer(
      state,
      chatPageActions.appendTextPart(loadingMessage.id, '001}} remains stable.')
    )

    expect(state[0]?.parts).toEqual([
      { type: 'text', text: 'Runway ' },
      { type: 'ref', fact_id: 'q_001' },
      { type: 'text', text: ' remains stable.' },
    ])
  })

  it('commits assistant completion from canonical parts and preserves valid selection', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact()
    const source = buildSource()
    const parts: AnalysisPart[] = [
      { type: 'text', text: 'Runway: ' },
      { type: 'ref', fact_id: fact.id },
    ]

    const state = chatPageReducer(
      [
        buildLoadingMessage({
          reasoningText: 'Streamed reasoning',
          selectedFactId: fact.id,
        }),
      ],
      chatPageActions.commitAssistantDone({
        messageId: 2,
        parts,
        facts: [fact],
        sources: [source],
        proposalGroups: [],
        usage: buildUsage(),
        durationMs: 1500,
        formulas: { runway_formula: '100-20' },
        formulaFactIds: { runway_formula: [fact.id] },
        interactionId: 'run-1',
        timestamp: '10:00:02',
        ref: 'REC-321',
      })
    )

    expect(state[0]).toMatchObject({
      isLoading: false,
      content: 'Runway: USD 100',
      parts,
      facts: [fact],
      sources: [source],
      usage: buildUsage(),
      durationMs: 1500,
      formulas: { runway_formula: '100-20' },
      formulaFactIds: { runway_formula: [fact.id] },
      reasoningText: 'Streamed reasoning',
      selectedFactId: fact.id,
      timestamp: '10:00:02',
      ref: 'REC-321',
      interactionId: 'run-1',
    })
    expect(state[0]).not.toHaveProperty('approvals')
  })

  it('does not fall back to reasoning token summary and clears stale fact selection on completion', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact({ id: 'fact-2', display_value: 'USD 200' })

    const state = chatPageReducer(
      [buildLoadingMessage({ selectedFactId: 'missing-fact', reasoningText: '' })],
      chatPageActions.commitAssistantDone({
        messageId: 2,
        parts: [{ type: 'ref', fact_id: fact.id }],
        facts: [fact],
        sources: [],
        proposalGroups: [],
        usage: buildUsage({ reasoning_tokens: 99 }),
        durationMs: 900,
        formulas: {},
        formulaFactIds: {},
        interactionId: 'run-2',
        timestamp: '10:00:03',
        ref: 'REC-222',
      })
    )

    expect(state[0]).toMatchObject({
      content: 'USD 200',
      selectedFactId: null,
    })
    expect(state[0]?.reasoningText).toBeUndefined()
  })

  it('preserves existing narrative when completion carries transient answer parts', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact()
    const existingParts: AnalysisPart[] = [
      { type: 'text', text: 'Runway: ' },
      { type: 'ref', fact_id: fact.id },
    ]

    const state = chatPageReducer(
      [
        buildLoadingMessage({
          content: 'Runway: USD 100',
          parts: existingParts,
          facts: [fact],
        }),
      ],
      chatPageActions.commitAssistantDone({
        messageId: 2,
        parts: null,
        facts: [],
        sources: [],
        proposalGroups: [],
        usage: buildUsage({ output_tokens: 4 }),
        durationMs: 700,
        formulas: {},
        formulaFactIds: {},
        interactionId: 'run-transient',
        timestamp: '10:00:04',
        ref: 'REC-444',
      })
    )

    expect(state[0]).toMatchObject({
      isLoading: false,
      content: 'Runway: USD 100',
      parts: existingParts,
      facts: [fact],
      interactionId: 'run-transient',
    })
  })

  it('sets feedback state on a strategist message', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const strategistMessage = buildLoadingMessage({
      isLoading: false,
      interactionId: 'run-1',
      feedback: null,
    })

    const next = chatPageReducer(
      [strategistMessage],
      chatPageActions.setMessageFeedback(strategistMessage.id, 'up', false)
    )

    expect(next[0]).toMatchObject({
      feedback: 'up',
      feedbackPending: false,
    })
  })

  it('commits assistant errors in place and marks the stream complete', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const loadingMessage = buildLoadingMessage({
      parts: [{ type: 'text', text: 'draft' }],
      facts: [buildFact()],
      sources: [buildSource()],
      usage: buildUsage(),
      durationMs: 800,
      runTimeline: [
        {
          kind: 'tool',
          callId: 'call-running',
          toolName: 'ledger_read',
          step: {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling Ledger Read',
            metadata: { display: { state: 'running' } },
          },
        },
      ],
    })

    let state = chatPageReducer(
      [loadingMessage],
      chatPageActions.commitAssistantError(loadingMessage.id, 'Boom')
    )
    state = chatPageReducer(state, chatPageActions.markSseComplete(loadingMessage.id))

    expect(state[0]).toMatchObject({
      role: 'strategist',
      content: 'Error: Boom',
      isLoading: false,
      sseComplete: true,
      parts: [],
      facts: [],
      sources: [],
      usage: null,
      durationMs: null,
    })
    expect(state[0]).not.toHaveProperty('approvals')
    expect(state[0]?.runTimeline).toMatchObject([
      {
        kind: 'tool',
        step: {
          action: 'Failed ledger_read: Boom',
          metadata: { status: 'error', summary: 'Boom', display: { state: 'error' } },
        },
      },
    ])
  })

  it('does not expose legacy approval actions', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact()

    const state = chatPageReducer(
      [
        buildLoadingMessage({
          isLoading: false,
          facts: [fact],
        }),
      ],
      chatPageActions.selectFact(2, fact.id)
    )

    expect(state[0]).toMatchObject({ selectedFactId: fact.id })

    const cleared = chatPageReducer(state, chatPageActions.selectFact(2, null))
    expect(cleared[0]).toMatchObject({ selectedFactId: null })
    expect(chatPageActions).not.toHaveProperty('upsertApproval')
    expect(chatPageActions).not.toHaveProperty('applyApprovalDecision')
  })
})

const buildStrategistMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 2,
  role: 'strategist',
  content: 'Your runway is healthy.',
  timestamp: '10:00:02',
  isLoading: false,
  sseComplete: true,
  interactionId: 'run-1',
  parts: [],
  facts: [],
  sources: [],
  proposalGroups: [],
  usage: null,
  durationMs: null,
  formulaFactIds: {},
  selectedFactId: null,
  feedback: null,
  feedbackPending: false,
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
      legacy_proposal_id: null,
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

describe('chatPageReducer merge_session_state (VES-168 a-session-state)', () => {
  it('merges a feedback vote onto the strategist row and leaves the matching user row untouched', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const userMessage = buildUserMessage({ id: 1, interactionId: 'run-1' })
    const strategistMessage = buildStrategistMessage({
      id: 2,
      interactionId: 'run-1',
      feedback: null,
    })
    const state = [userMessage, strategistMessage]

    const next = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-1': 'up' },
        proposalGroups: {},
      })
    )

    // The user row shares the interactionId but must be returned by reference,
    // unmodified (no vote/proposal state belongs to it).
    expect(next[0]).toBe(userMessage)
    expect(next[0]).not.toHaveProperty('feedback', 'up')
    // The strategist (answer) row receives the vote.
    expect(next[1]).toMatchObject({ feedback: 'up' })
    expect(next).not.toBe(state)
  })

  it('does not overwrite a row whose feedback is pending', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const strategistMessage = buildStrategistMessage({
      interactionId: 'run-1',
      feedback: null,
      feedbackPending: true,
    })
    const state = [strategistMessage]

    const next = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-1': 'up' },
        proposalGroups: {},
      })
    )

    // Optimistic in-flight vote wins: the merge is a no-op (same ref).
    expect(next).toBe(state)
    expect(next[0]).toMatchObject({ feedback: null, feedbackPending: true })
  })

  it('upserts proposal groups onto the matching strategist row', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const group = buildProposalGroup()
    const strategistMessage = buildStrategistMessage({
      interactionId: 'run-1',
      proposalGroups: [],
      runTimeline: [{ kind: 'proposal', groupId: group.group_id, proposalGroup: group }],
    })
    const state = [strategistMessage]

    const next = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: {},
        proposalGroups: { 'run-1': [group] },
      })
    )

    expect(next).not.toBe(state)
    expect(next[0].proposalGroups).toEqual([group])

    // Upsert (not append): a later revision of the same group_id replaces it in place.
    const updatedGroup = buildProposalGroup({ version: 2, status: 'approved' })
    const upserted = chatPageReducer(
      next,
      chatPageActions.mergeSessionState({
        feedbackVotes: {},
        proposalGroups: { 'run-1': [updatedGroup] },
      })
    )
    expect(upserted[0].proposalGroups).toHaveLength(1)
    expect(upserted[0].proposalGroups?.[0]).toMatchObject({
      group_id: 'pg-1',
      version: 2,
      status: 'approved',
    })
    expect(upserted[0].runTimeline).toMatchObject([
      {
        kind: 'proposal',
        groupId: 'pg-1',
        proposalGroup: { version: 2, status: 'approved' },
      },
    ])
  })

  it('returns the same state reference when the merge changes nothing, and a new array otherwise', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const strategistMessage = buildStrategistMessage({ interactionId: 'run-1', feedback: 'up' })
    const state = [strategistMessage]

    // No-op: the vote already matches and no proposal groups are supplied.
    const noop = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-1': 'up' },
        proposalGroups: {},
      })
    )
    expect(noop).toBe(state)

    // Real change: a flipped vote yields a fresh array (so useSyncExternalStore re-renders).
    const changed = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-1': 'down' },
        proposalGroups: {},
      })
    )
    expect(changed).not.toBe(state)
    expect(changed[0]).toMatchObject({ feedback: 'down' })
  })

  it('leaves state unchanged when the payload interactionId is absent from the transcript', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const state = [
      buildUserMessage({ id: 1, interactionId: 'run-1' }),
      buildStrategistMessage({ id: 2, interactionId: 'run-1', feedback: null }),
    ]

    const next = chatPageReducer(
      state,
      chatPageActions.mergeSessionState({
        feedbackVotes: { 'run-999': 'up' },
        proposalGroups: { 'run-999': [buildProposalGroup({ group_id: 'pg-999' })] },
      })
    )

    expect(next).toBe(state)
  })
})
