import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { ChatMessage } from '../types'

vi.mock('../ThinkingBlock', () => ({
  ThinkingBlock: ({
    steps,
    isComplete,
    reasoningText,
  }: {
    steps: unknown[]
    isComplete: boolean
    reasoningText?: string
  }) => (
    <div data-testid="thinking-block">
      {steps.length}:{String(isComplete)}|{reasoningText ?? ''}
    </div>
  ),
}))

vi.mock('../ToolPermissionCard', () => ({
  ToolPermissionCard: ({
    permission,
    proposalGroup,
    onDecision,
    onApproveProposalGroup,
    onRejectProposalGroup,
  }: {
    permission?: { callId: string; toolName: string; status: string }
    proposalGroup?: { group_id: string; status: string }
    onDecision?: (callId: string, approved: boolean) => Promise<void> | void
    onApproveProposalGroup?: (
      messageId: number,
      groupId: string,
      version: number
    ) => Promise<void> | void
    onRejectProposalGroup?: (
      messageId: number,
      groupId: string,
      version: number
    ) => Promise<void> | void
  }) => (
    <div
      data-testid={
        proposalGroup
          ? `proposal-group-${proposalGroup.group_id}`
          : `tool-permission-${permission?.callId ?? 'unknown'}`
      }
    >
      {proposalGroup
        ? `group:${proposalGroup.status}`
        : `${permission?.toolName}:${permission?.status}`}
      {proposalGroup && onApproveProposalGroup ? (
        <button
          type="button"
          onClick={() => {
            void onApproveProposalGroup(42, proposalGroup.group_id, 3)
          }}
        >
          approve group {proposalGroup.group_id}
        </button>
      ) : null}
      {proposalGroup && onRejectProposalGroup ? (
        <button
          type="button"
          onClick={() => {
            void onRejectProposalGroup(42, proposalGroup.group_id, 3)
          }}
        >
          reject group {proposalGroup.group_id}
        </button>
      ) : null}
      {permission && onDecision ? (
        <button
          type="button"
          onClick={() => {
            void onDecision(permission.callId, true)
          }}
        >
          allow {permission.callId}
        </button>
      ) : null}
    </div>
  ),
}))

vi.mock('../AskQuestionCard', () => ({
  ASK_USER_QUESTION_TOOL_NAME: 'ask_user_question',
  AskQuestionCard: ({
    permission,
  }: {
    permission: {
      callId: string
      status: string
      arguments?: { answers?: Record<string, string> }
    }
  }) => (
    <div data-testid={`ask-question-${permission.callId}`}>
      ask:{permission.status}|{JSON.stringify(permission.arguments?.answers ?? {})}
    </div>
  ),
}))

vi.mock('@/components/widgets', () => ({
  StructuredDocumentRenderer: ({
    parts,
    facts,
    selectedFactId,
    onFactSelect,
  }: {
    parts: Record<string, unknown>[]
    facts: { id: string; display_value: string }[]
    selectedFactId?: string | null
    onFactSelect?: (factId: string) => void
  }) => (
    <div data-testid="structured-document-renderer">
      <div data-testid="structured-document-parts">{JSON.stringify(parts)}</div>
      <div data-testid="structured-document-facts">
        selected:{selectedFactId ?? 'none'}|{facts.map((fact) => fact.display_value).join(',')}
      </div>
      <button
        type="button"
        onClick={() => {
          if (facts[0]) {
            onFactSelect?.(facts[0].id)
          }
        }}
      >
        select fact
      </button>
    </div>
  ),
  ReferenceList: ({
    scopeId,
    selectedFactId,
    facts,
  }: {
    scopeId?: string
    selectedFactId?: string | null
    facts?: { id: string }[]
  }) => (
    <div data-testid="reference-list">
      scope:{scopeId ?? 'none'}|selected:{selectedFactId ?? 'none'}|facts:
      {facts?.map((fact) => fact.id).join(',') ?? ''}
    </div>
  ),
  FormulaAccordion: ({
    formulas,
  }: {
    formulas: Record<string, string>
  }) => <div data-testid="formula-accordion">{Object.keys(formulas).join(',')}</div>,
  Markdown: ({
    content,
    scopeId,
  }: {
    content: string
    scopeId?: string
  }) => (
    <div data-testid="markdown-fallback">
      scope:{scopeId ?? 'none'}|{content}
    </div>
  ),
}))

const buildFact = (
  overrides: Partial<{
    id: string
    source: 'quant' | 'calc' | 'scout'
    kind: 'metric' | 'price' | 'ratio' | 'cashflow' | 'simulation' | 'derived'
    label: string
    display_value: string
    query_timestamp: string
    fact_scope: 'user_financial' | 'external_market' | 'derived'
    url: string
  }> = {}
) => ({
  id: 'fact-1',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-28T10:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

const buildMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 42,
  role: 'strategist',
  content: 'Structured answer',
  timestamp: '10:00:00',
  isLoading: false,
  sseComplete: true,
  thinkingSteps: [
    {
      type: 'log',
      agent: 'orchestrator',
      action: 'Completed quant_scan',
      timestamp: 1000,
      elapsed_ms: 12,
    },
  ],
  thinkingStartTime: 1000,
  parts: [
    { type: 'text', text: 'Runway is ' },
    { type: 'ref', fact_id: 'fact-1' },
  ],
  facts: [buildFact()],
  sources: [
    {
      url: 'https://example.com/runway-report',
      title: 'Runway report',
      source_type: 'web',
    },
  ],
  proposalGroups: [
    {
      group_id: 'group-1',
      kind: 'transaction_batch',
      status: 'pending',
      title: '1 transaction ready',
      summary: 'Review and approve the transaction below.',
      version: 3,
      items: [
        {
          item_id: 'item-1',
          display_order: 1,
          action_type: 'create_transaction',
          status: 'pending',
          execution_result: null,
          legacy_proposal_id: 'proposal-1',
          current_revision: {
            revision_id: 'rev-1',
            summary: 'Record runway adjustment',
            details: { amount: 42 },
            impact_snapshot: { cash_delta: -42 },
            payload: { description: 'Record runway adjustment', amount: 42, currency: 'HKD' },
            status: 'pending',
          },
        },
      ],
    },
  ],
  toolPermissions: [
    {
      callId: 'call-1',
      toolName: 'delete_transaction',
      arguments: { amount: 42 },
      decision: 'ask',
      status: 'pending',
      reason: 'Approval required.',
      matchedRule: 'requires-user-interaction',
    },
  ],
  formulas: {
    runway_math: '100-20',
  },
  selectedFactId: null,
  references: [],
  ...overrides,
})

describe('StructuredStrategistRow', () => {
  it('keeps the existing Thinking block for onboarding tool activity', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          isLoading: true,
          sseComplete: false,
          content: '',
          thinkingSteps: [
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Updated onboarding draft',
              metadata: { tool: 'onboarding_profile_goals_draft_update' },
            },
          ],
        })}
        onFactSelect={vi.fn()}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent('1:false')
  })

  it('exports the extracted strategist row boundary', async () => {
    await expect(import('../StructuredStrategistRow')).resolves.toHaveProperty(
      'StructuredStrategistRow'
    )
  })

  it('renders structured strategist surfaces and delegates callbacks', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const onFactSelect = vi.fn()
    const onApproveProposalGroup = vi.fn()
    const onRejectProposalGroup = vi.fn()
    const onToolPermissionDecision = vi.fn()

    render(
      <StructuredStrategistRow
        msg={buildMessage()}
        onFactSelect={onFactSelect}
        onApproveProposalGroup={onApproveProposalGroup}
        onRejectProposalGroup={onRejectProposalGroup}
        onToolPermissionDecision={onToolPermissionDecision}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent('1:true|')
    expect(screen.getByTestId('strategist-row-logo').querySelector('img')).toBeInTheDocument()
    expect(screen.getByTestId('strategist-row-logo').querySelector('svg')).not.toBeInTheDocument()
    expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    expect(screen.getByTestId('formula-accordion')).toHaveTextContent('runway_math')
    expect(screen.queryByTestId('reference-list')).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-permission-call-1')).toHaveTextContent(
      'delete_transaction:pending'
    )
    expect(screen.getByTestId('proposal-group-group-1')).toHaveTextContent('group:pending')
    expect(screen.getByText('Sources')).toBeInTheDocument()
    expect(screen.getByTitle('example.com')).toHaveAttribute(
      'href',
      'https://example.com/runway-report'
    )

    fireEvent.click(screen.getByRole('button', { name: 'select fact' }))
    expect(onFactSelect).toHaveBeenCalledWith(42, 'fact-1')

    fireEvent.click(screen.getByRole('button', { name: 'approve group group-1' }))
    expect(onApproveProposalGroup).toHaveBeenCalledWith(42, 'group-1', 3)

    fireEvent.click(screen.getByRole('button', { name: 'reject group group-1' }))
    expect(onRejectProposalGroup).toHaveBeenCalledWith(42, 'group-1', 3)

    fireEvent.click(screen.getByRole('button', { name: 'allow call-1' }))
    expect(onToolPermissionDecision).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ callId: 'call-1' }),
      true
    )
  })

  it('keeps evidence hidden but exposes pending tool permissions during an active stream', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const onToolPermissionDecision = vi.fn()

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          isLoading: true,
          sseComplete: false,
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={onToolPermissionDecision}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent('1:false|')
    expect(screen.getByTestId('strategist-row-logo').querySelector('svg')).toBeInTheDocument()
    expect(screen.getByTestId('strategist-row-logo').querySelector('img')).not.toBeInTheDocument()
    expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    expect(screen.queryByTestId('reference-list')).not.toBeInTheDocument()
    expect(screen.queryByTestId('formula-accordion')).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-permission-call-1')).toHaveTextContent(
      'delete_transaction:pending'
    )
    expect(screen.queryByTestId('proposal-group-group-1')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'allow call-1' }))
    expect(onToolPermissionDecision).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ callId: 'call-1' }),
      true
    )
  })

  it('renders feedback controls for persisted assistant turns', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const onFeedback = vi.fn()

    render(
      <StructuredStrategistRow
        msg={buildMessage({ interactionId: 'run-1', feedback: 'up' })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
        onFeedback={onFeedback}
      />
    )

    expect(screen.getByRole('button', { name: 'like response' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )

    fireEvent.click(screen.getByRole('button', { name: 'dislike response' }))
    expect(onFeedback).toHaveBeenCalledWith(42, 'down')

    fireEvent.click(screen.getByRole('button', { name: 'like response' }))
    expect(onFeedback).toHaveBeenCalledWith(42, null)
  })

  it('renders fallback markdown content when no valid parts are available', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Analysis complete.',
          parts: [],
          facts: [],
          formulas: {},
          sources: [],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('structured-document-renderer')).not.toBeInTheDocument()
    expect(screen.getByTestId('markdown-fallback')).toHaveTextContent(
      'scope:message-42|Analysis complete.'
    )
  })

  it('exposes tool permission actions after history hydrate (sseComplete omitted)', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          sseComplete: undefined,
          toolPermissions: [
            {
              callId: '2',
              toolName: 'delete_transaction',
              arguments: { amount: 88.2 },
              decision: 'ask',
              status: 'pending',
              reason: 'Approval required.',
              matchedRule: 'requires-user-interaction',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('tool-permission-2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'allow 2' })).toBeInTheDocument()
  })

  it('hides resolved tool permission echo with empty arguments on follow-up assistant turn', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [
            {
              callId: 'call-echo',
              toolName: 'delete_transaction',
              arguments: {},
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matchedRule: 'user-decision',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('tool-permission-call-echo')).not.toBeInTheDocument()
  })

  it('still shows resolved tool permission when arguments were preserved', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [
            {
              callId: 'call-kept',
              toolName: 'delete_transaction',
              arguments: { amount: 12 },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matchedRule: 'user-decision',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('tool-permission-call-kept')).toBeInTheDocument()
  })

  it('does not render answered ask-user-question cards in completed strategist rows', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [
            {
              callId: 'call-ask-1',
              toolName: 'ask_user_question',
              arguments: {
                questions: [
                  {
                    header: 'Account',
                    question: 'Which account?',
                    multiSelect: false,
                    options: [
                      { label: 'Checking', description: 'Main' },
                      { label: 'Credit', description: 'Card' },
                    ],
                  },
                ],
                answers: { 'Which account?': 'Checking' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matchedRule: 'user-decision',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('ask-question-call-ask-1')).not.toBeInTheDocument()
  })

  it('keeps proposal groups visible when an answered ask-user-question is present', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [
            {
              callId: 'call-ask-1',
              toolName: 'ask_user_question',
              arguments: {
                questions: [
                  {
                    header: 'Account',
                    question: 'Which account?',
                    multiSelect: false,
                    options: [
                      { label: 'Checking', description: 'Main' },
                      { label: 'Credit', description: 'Card' },
                    ],
                  },
                ],
                answers: { 'Which account?': 'Checking' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matchedRule: 'user-decision',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('ask-question-call-ask-1')).not.toBeInTheDocument()
    expect(screen.getByTestId('proposal-group-group-1')).toBeInTheDocument()
  })

  it('hides resolved ask-user-question echo rows when questions are absent', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [
            {
              callId: 'call-ask-echo',
              toolName: 'ask_user_question',
              arguments: {
                answers: { 'Which account?': 'Checking' },
              },
              decision: 'allow',
              status: 'allowed',
              reason: 'User approved the action.',
              matchedRule: 'user-decision',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('ask-question-call-ask-echo')).not.toBeInTheDocument()
  })
})
