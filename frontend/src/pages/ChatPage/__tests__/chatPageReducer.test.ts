import type { AnalysisPart, FactRow, SourceRow, UsageSummary } from '@/shared/api/streaming'
import { describe, expect, it } from 'vitest'
import type {
  ApprovalRequest,
  ChatMessage,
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
    selectFact: (messageId: number, factId: string) => unknown
    appendThinkingChunks: (messageId: number, chunks: ThinkingTimelineEvent[]) => unknown
    appendReasoningText: (messageId: number, text: string) => unknown
    upsertFact: (messageId: number, fact: FactRow) => unknown
    upsertSource: (messageId: number, source: SourceRow) => unknown
    upsertApproval: (messageId: number, approval: ApprovalRequest) => unknown
    upsertToolPermission: (messageId: number, permission: ToolPermissionState) => unknown
    appendTextPart: (messageId: number, text: string) => unknown
    appendRefPart: (messageId: number, factId: string) => unknown
    commitAssistantDone: (payload: {
      messageId: number
      parts: AnalysisPart[]
      facts: FactRow[]
      sources: SourceRow[]
      approvals: ApprovalRequest[]
      usage: UsageSummary | null
      durationMs: number | null
      formulas: Record<string, string>
      formulaFactIds: Record<string, string[]>
      timestamp: string
      ref: string
    }) => unknown
    commitAssistantError: (messageId: number, errorMessage: string) => unknown
    markSseComplete: (messageId: number) => unknown
    applyApprovalDecision: (payload: {
      messageId: number
      proposalId: string
      status: 'approved' | 'rejected' | 'pending'
      executionResult: Record<string, unknown> | null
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
  approvals: [],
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

const buildApproval = (overrides: Partial<ApprovalRequest> = {}): ApprovalRequest => ({
  proposal_id: 'prop-1',
  action_type: 'create_transaction',
  summary: 'Record runway adjustment',
  details: { amount: 10 },
  impact: { cash_delta: -10 },
  status: 'pending',
  executionResult: null,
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
    const approval = buildApproval()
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
    state = chatPageReducer(state, chatPageActions.upsertApproval(loadingMessage.id, approval))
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
      approvals: [approval],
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
    const approval = buildApproval()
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
        approvals: [approval],
        proposalGroups: [],
        usage: buildUsage(),
        durationMs: 1500,
        formulas: { runway_formula: '100-20' },
        formulaFactIds: { runway_formula: [fact.id] },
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
      approvals: [approval],
      usage: buildUsage(),
      durationMs: 1500,
      formulas: { runway_formula: '100-20' },
      formulaFactIds: { runway_formula: [fact.id] },
      reasoningText: 'Streamed reasoning',
      selectedFactId: fact.id,
      timestamp: '10:00:02',
      ref: 'REC-321',
    })
  })

  it('falls back to reasoning token summary and clears stale fact selection on completion', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact({ id: 'fact-2', display_value: 'USD 200' })

    const state = chatPageReducer(
      [buildLoadingMessage({ selectedFactId: 'missing-fact', reasoningText: '' })],
      chatPageActions.commitAssistantDone({
        messageId: 2,
        parts: [{ type: 'ref', fact_id: fact.id }],
        facts: [fact],
        sources: [],
        approvals: [],
        proposalGroups: [],
        usage: buildUsage({ reasoning_tokens: 99 }),
        durationMs: 900,
        formulas: {},
        formulaFactIds: {},
        timestamp: '10:00:03',
        ref: 'REC-222',
      })
    )

    expect(state[0]).toMatchObject({
      content: 'USD 200',
      reasoningText: 'Used 99 reasoning tokens.',
      selectedFactId: null,
    })
  })

  it('commits assistant errors in place and marks the stream complete', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const loadingMessage = buildLoadingMessage({
      parts: [{ type: 'text', text: 'draft' }],
      facts: [buildFact()],
      sources: [buildSource()],
      approvals: [buildApproval()],
      usage: buildUsage(),
      durationMs: 800,
    })

    let state = chatPageReducer(
      [loadingMessage],
      chatPageActions.commitAssistantError(loadingMessage.id, 'Boom')
    )
    state = chatPageReducer(state, chatPageActions.markSseComplete(loadingMessage.id))

    expect(state[0]).toMatchObject({
      role: 'system',
      content: 'Error: Boom',
      isLoading: false,
      sseComplete: true,
      parts: [],
      facts: [],
      sources: [],
      approvals: [],
      usage: null,
      durationMs: null,
    })
  })

  it('selects facts and applies approval decisions to existing strategist messages', async () => {
    const { chatPageReducer, chatPageActions } = await loadReducerModule()
    const fact = buildFact()
    const approval = buildApproval()

    let state = chatPageReducer(
      [
        buildLoadingMessage({
          isLoading: false,
          facts: [fact],
          approvals: [approval],
        }),
      ],
      chatPageActions.selectFact(2, fact.id)
    )

    state = chatPageReducer(
      state,
      chatPageActions.applyApprovalDecision({
        messageId: 2,
        proposalId: approval.proposal_id,
        status: 'approved',
        executionResult: { transaction_id: 'tx-1' },
      })
    )

    expect(state[0]).toMatchObject({
      selectedFactId: fact.id,
      approvals: [
        {
          ...approval,
          status: 'approved',
          executionResult: { transaction_id: 'tx-1' },
        },
      ],
    })
  })
})
