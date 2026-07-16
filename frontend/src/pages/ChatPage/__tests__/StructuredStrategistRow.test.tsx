import { fireEvent, render, screen, within } from '@testing-library/react'
import { type ReactNode, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { ChatMessage } from '../types'

vi.mock('../ThinkingBlock', async () => {
  const actual = await vi.importActual<typeof import('../ThinkingBlock')>('../ThinkingBlock')
  return {
    ...actual,
    ThinkingBlock: ({
      steps,
      isComplete,
      reasoningText,
      runTimeline = [],
      renderRunItem,
      collapseOnComplete,
    }: {
      steps: unknown[]
      isComplete: boolean
      reasoningText?: string
      runTimeline?: NonNullable<ChatMessage['runTimeline']>
      collapseOnComplete?: boolean
      renderRunItem?: (
        item: Exclude<NonNullable<ChatMessage['runTimeline']>[number], { kind: 'commentary' }>
      ) => ReactNode
    }) => {
      const [expanded, setExpanded] = useState(true)
      return (
        <div
          data-testid="thinking-block"
          data-collapse-on-complete={String(collapseOnComplete ?? false)}
        >
          <button type="button" onClick={() => setExpanded((value) => !value)}>
            Toggle work block
          </button>
          {steps.length}:{String(isComplete)}|{reasoningText ?? ''}
          {steps.map((step, index) =>
            typeof step === 'object' && step !== null && 'action' in step ? (
              <span key={index} data-testid="thinking-step-action">
                {String(step.action)}
              </span>
            ) : null
          )}
          {expanded ? (
            <div data-run-activity-timeline>
              {runTimeline.map((item) =>
                item.kind === 'commentary' ? (
                  <div key={item.itemId} data-run-timeline-item="commentary">
                    {item.text}
                  </div>
                ) : (
                  <div
                    key={
                      'callId' in item
                        ? item.callId
                        : 'groupId' in item
                          ? item.groupId
                          : item.itemId
                    }
                    data-run-timeline-item={item.kind}
                  >
                    {renderRunItem?.(item)}
                  </div>
                )
              )}
            </div>
          ) : null}
        </div>
      )
    },
    ToolActivityRow: ({ step }: { step: Parameters<typeof actual.ToolActivityRow>[0]['step'] }) => (
      <div data-testid="tool-activity-row">
        <actual.ToolActivityRow step={step} />
      </div>
    ),
  }
})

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
    renderProposalRef,
  }: {
    parts: Record<string, unknown>[]
    facts: { id: string; display_value: string }[]
    selectedFactId?: string | null
    onFactSelect?: (factId: string) => void
    renderProposalRef?: (groupId: string) => ReactNode
  }) => (
    <div data-testid="structured-document-renderer">
      <div data-testid="structured-document-parts">{JSON.stringify(parts)}</div>
      <div data-testid="structured-document-flow">
        {parts.map((part, index) =>
          part.type === 'text' ? (
            <span key={`text-${index}`}>{String(part.text ?? '')}</span>
          ) : part.type === 'proposal_ref' && typeof part.group_id === 'string' ? (
            <div key={`proposal-${part.group_id}`} data-inline-proposal-ref={part.group_id}>
              {renderProposalRef?.(part.group_id)}
            </div>
          ) : null
        )}
      </div>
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

  it('renders commentary and tool activity in stream order before the final answer', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          thinkingSteps: [
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Finished Quant Scan',
              metadata: { tool: 'quant_scan', call_id: 'call-1' },
            },
          ],
          runTimeline: [
            {
              kind: 'commentary',
              itemId: 'message-1',
              phase: 'commentary',
              text: 'First progress update.',
            },
            {
              kind: 'tool',
              callId: 'call-1',
              toolName: 'quant_scan',
              step: {
                type: 'log',
                agent: 'orchestrator',
                action: 'Finished Quant Scan',
              },
            },
            {
              kind: 'tool',
              callId: 'call-2',
              toolName: 'ledger_read',
              step: {
                type: 'log',
                agent: 'orchestrator',
                action: 'Finished Ledger Read',
              },
            },
            {
              kind: 'commentary',
              itemId: 'message-2',
              phase: 'commentary',
              text: 'Second progress update.',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    const text = container.textContent ?? ''
    expect(text.indexOf('First progress update.')).toBeLessThan(text.indexOf('Finished Quant Scan'))
    expect(text.indexOf('Finished Quant Scan')).toBeLessThan(
      text.indexOf('Second progress update.')
    )
    expect(text.indexOf('Second progress update.')).toBeLessThan(text.indexOf('select fact'))
    const runTimeline = container.querySelector('[data-run-activity-timeline]')
    expect(runTimeline).toHaveTextContent('First progress update.')
    expect(runTimeline).toHaveTextContent('Second progress update.')
    expect(screen.getAllByTestId('tool-activity-row')).toHaveLength(2)
    expect(screen.getByTestId('thinking-block')).toBeInTheDocument()
    expect(text.match(/Finished Quant Scan/g)).toHaveLength(1)
    expect(runTimeline).not.toContainElement(screen.getByText('select fact'))
  })

  it('uses work updates as transient header state instead of durable timeline rows', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          isLoading: false,
          sseComplete: false,
          thinkingSteps: [],
          runTimeline: [
            {
              kind: 'work_update',
              itemId: 'run-1:work:provider-turn:0',
              providerTurn: 0,
              state: 'working',
              labelKey: 'working',
              relatedCallIds: ['call-1'],
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('thinking-block')).toBeInTheDocument()
    expect(container.querySelector('[data-run-timeline-item="work_update"]')).toBeNull()
    expect(screen.queryByTestId('tool-activity-row')).not.toBeInTheDocument()
  })

  it('keeps an inline permission card between commentary and the final answer', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const permission = {
      callId: 'call-inline',
      toolName: 'delete_transaction',
      arguments: { amount: 42 },
      decision: 'ask' as const,
      status: 'pending' as const,
      reason: 'Approval required.',
      matchedRule: 'requires-user-interaction',
    }
    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Verified final answer.',
          parts: [{ type: 'text', text: 'Verified final answer.' }],
          thinkingSteps: [],
          proposalGroups: [],
          toolPermissions: [permission],
          runTimeline: [
            {
              kind: 'commentary',
              itemId: 'commentary-a',
              phase: 'commentary',
              text: 'Commentary A',
            },
            {
              kind: 'permission',
              callId: permission.callId,
              permission,
            },
            {
              kind: 'commentary',
              itemId: 'commentary-b',
              phase: 'commentary',
              text: 'Commentary B',
            },
            {
              kind: 'final_answer',
              itemId: 'final-answer',
              text: 'Verified final answer.',
              status: 'completed',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    const text = container.textContent ?? ''
    expect(text.indexOf('Commentary A')).toBeLessThan(text.indexOf('delete_transaction:pending'))
    expect(text.indexOf('delete_transaction:pending')).toBeLessThan(text.indexOf('Commentary B'))
    expect(text.indexOf('Commentary B')).toBeLessThan(text.indexOf('Verified final answer.'))
    expect(container.querySelectorAll('[data-run-timeline-item="final_answer"]')).toHaveLength(1)
  })

  it('renders a hydrated proposal card at the proposal_ref position outside the work block', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const proposalGroup = buildMessage().proposalGroups?.[0]
    if (!proposalGroup) {
      throw new Error('proposal fixture is required')
    }
    const timelineSnapshot = {
      ...proposalGroup,
      version: 1,
      status: 'pending',
    }
    const hydratedGroup = {
      ...proposalGroup,
      version: 3,
      status: 'approved',
    }

    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Verified final answer.',
          parts: [
            { type: 'text', text: 'Please review the proposal below.' },
            { type: 'proposal_ref', group_id: hydratedGroup.group_id },
            { type: 'text', text: 'I will continue after approval.' },
          ],
          thinkingSteps: [],
          proposalGroups: [hydratedGroup],
          toolPermissions: [],
          runTimeline: [
            {
              kind: 'commentary',
              itemId: 'proposal-commentary',
              phase: 'commentary',
              text: 'Preparing the proposed change.',
            },
            {
              kind: 'proposal',
              groupId: timelineSnapshot.group_id,
              proposalGroup: timelineSnapshot,
            },
            {
              kind: 'final_answer',
              itemId: 'proposal-final-answer',
              text: 'Verified final answer.',
              status: 'completed',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    const card = screen.getByTestId('proposal-group-group-1')
    const workBlock = screen.getByTestId('thinking-block')
    const proposalActivity = within(workBlock).getByTestId('tool-activity-row')

    expect(screen.getAllByTestId('proposal-group-group-1')).toHaveLength(1)
    expect(card).toHaveTextContent('group:approved')
    expect(card.closest('[data-testid="thinking-block"]')).toBeNull()
    expect(proposalActivity).toHaveTextContent('Approved 1 transaction proposal')
    expect(workBlock).toHaveAttribute('data-collapse-on-complete', 'true')
    const answerFlow = screen.getByTestId('structured-document-flow')
    expect(answerFlow.textContent?.indexOf('Please review the proposal below.')).toBeLessThan(
      answerFlow.textContent?.indexOf('group:approved') ?? -1
    )
    expect(answerFlow.textContent?.indexOf('group:approved')).toBeLessThan(
      answerFlow.textContent?.indexOf('I will continue after approval.') ?? -1
    )
    expect(container.querySelectorAll('[data-inline-proposal-ref="group-1"]')).toHaveLength(1)

    fireEvent.click(within(workBlock).getByRole('button', { name: 'Toggle work block' }))

    expect(within(workBlock).queryByTestId('tool-activity-row')).not.toBeInTheDocument()
    expect(card).toBeVisible()
  })

  it('keeps an unanchored legacy proposal after the complete narrative', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const proposalGroup = buildMessage().proposalGroups?.[0]
    if (!proposalGroup) {
      throw new Error('proposal fixture is required')
    }

    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          streamVersion: 'langgraph_runtime_v1',
          content: 'Legacy answer directs the user to the proposal below.',
          parts: [{ type: 'text', text: 'Legacy answer directs the user to the proposal below.' }],
          proposalGroups: [proposalGroup],
          runTimeline: [
            {
              kind: 'final_answer',
              itemId: 'legacy-proposal-answer',
              text: 'Legacy answer directs the user to the proposal below.',
              status: 'completed',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    const body = container.querySelector('[data-final-answer-body]')
    const card = screen.getByTestId('proposal-group-group-1')
    expect(body).not.toBeNull()
    expect(body?.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(card.closest('[data-inline-proposal-ref]')).toBeNull()
  })

  it('does not invent a position for an unanchored v2 proposal', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const proposalGroup = buildMessage().proposalGroups?.[0]
    if (!proposalGroup) {
      throw new Error('proposal fixture is required')
    }

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          streamVersion: 'langgraph_runtime_v2',
          content: 'Canonical v2 answer without a proposal anchor.',
          parts: [{ type: 'text', text: 'Canonical v2 answer without a proposal anchor.' }],
          proposalGroups: [proposalGroup],
          runTimeline: [
            {
              kind: 'proposal',
              groupId: proposalGroup.group_id,
              proposalGroup,
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('proposal-group-group-1')).not.toBeInTheDocument()
    expect(screen.getByTestId('thinking-block')).toHaveTextContent(
      'Prepared 1 transaction proposal'
    )
  })

  it('labels Goal funds proposal activity without the legacy savings transfer noun', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const proposalGroup = buildMessage().proposalGroups?.[0]
    if (!proposalGroup) {
      throw new Error('proposal fixture is required')
    }
    const goalFundsGroup = {
      ...proposalGroup,
      group_id: 'goal-funds-group',
      kind: 'goal_funds',
    }

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          streamVersion: 'langgraph_runtime_v2',
          proposalGroups: [goalFundsGroup],
          runTimeline: [
            {
              kind: 'proposal',
              groupId: goalFundsGroup.group_id,
              proposalGroup: goalFundsGroup,
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent('Prepared 1 goal funds proposal')
    expect(screen.getByTestId('thinking-block')).not.toHaveTextContent('savings transfer')
  })

  it('lets completed work collapse while its proposal is still pending user review', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const proposalGroup = buildMessage().proposalGroups?.[0]
    if (!proposalGroup) {
      throw new Error('proposal fixture is required')
    }

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          thinkingSteps: [],
          proposalGroups: [proposalGroup],
          toolPermissions: [],
          runTimeline: [
            {
              kind: 'proposal',
              groupId: proposalGroup.group_id,
              proposalGroup,
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveAttribute(
      'data-collapse-on-complete',
      'true'
    )
    expect(screen.getByTestId('proposal-group-group-1')).toBeInTheDocument()
  })

  it('keeps a compact question event in the timeline and exposes resolved answers on demand', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const pending = {
      callId: 'call-question-inline',
      toolName: 'ask_user_question',
      arguments: {
        questions: [
          {
            question_id: 'question-account',
            header: 'Account',
            question: 'Which account?',
            multiSelect: false,
            options: [
              { label: 'Checking', description: 'Primary account' },
              { label: 'Savings', description: 'Reserve account' },
            ],
          },
        ],
      },
      decision: 'ask' as const,
      status: 'pending' as const,
      reason: 'More context is needed.',
      matchedRule: 'ask-user',
    }
    const timeline = (
      permission: typeof pending | (typeof pending & { status: 'allowed'; decision: 'allow' })
    ) => [
      {
        kind: 'commentary' as const,
        itemId: 'before-question',
        phase: 'commentary' as const,
        text: 'Before question',
      },
      {
        kind: 'ask_question' as const,
        callId: permission.callId,
        permission,
      },
      {
        kind: 'commentary' as const,
        itemId: 'after-question',
        phase: 'commentary' as const,
        text: 'After question',
      },
    ]

    const { container, rerender } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [pending],
          runTimeline: timeline(pending),
          thinkingSteps: [
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Asking question',
              metadata: {
                tool: 'ask_user_question',
                call_id: pending.callId,
              },
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
        onAskUserQuestionSubmit={vi.fn()}
      />
    )

    const pendingText = container.textContent ?? ''
    expect(screen.queryByTestId('ask-question-call-question-inline')).not.toBeInTheDocument()
    expect(pendingText).toContain('Asking 1 question')
    expect(pendingText).not.toContain('Which account?')
    expect(pendingText.indexOf('Before question')).toBeLessThan(
      pendingText.indexOf('Asking 1 question')
    )
    expect(pendingText.indexOf('Asking 1 question')).toBeLessThan(
      pendingText.indexOf('After question')
    )
    expect(
      screen
        .queryAllByTestId('thinking-step-action')
        .some((node) => node.textContent === 'Asking question')
    ).toBe(false)

    const resolved = {
      ...pending,
      arguments: {
        ...pending.arguments,
        answers: { 'question-account': 'Checking' },
      },
      decision: 'allow' as const,
      status: 'allowed' as const,
    }
    rerender(
      <StructuredStrategistRow
        msg={buildMessage({
          toolPermissions: [resolved],
          runTimeline: timeline(resolved),
          thinkingSteps: [
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Asked 1 question',
              metadata: {
                tool: 'ask_user_question',
                call_id: pending.callId,
                arguments: resolved.arguments,
              },
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
        onAskUserQuestionSubmit={vi.fn()}
      />
    )

    expect(screen.queryByTestId('ask-question-call-question-inline')).not.toBeInTheDocument()
    expect(
      [...container.querySelectorAll('[data-run-timeline-item]')].map((node) =>
        node.getAttribute('data-run-timeline-item')
      )
    ).toEqual(['commentary', 'ask_question', 'commentary'])
    expect(screen.queryByText('Which account?')).not.toBeInTheDocument()

    const answeredActivity = screen.getByRole('button', { name: /Asked 1 question/ })
    expect(screen.getAllByRole('button', { name: /Asked 1 question/ })).toHaveLength(1)
    expect(answeredActivity).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(answeredActivity)

    expect(answeredActivity).toHaveAttribute('aria-expanded', 'true')
    const answeredTimelineItem = answeredActivity.closest('[data-run-timeline-item="ask_question"]')
    expect(answeredTimelineItem).not.toBeNull()
    expect(
      within(answeredTimelineItem as HTMLElement).getByText('Which account?')
    ).toBeInTheDocument()
    expect(within(answeredTimelineItem as HTMLElement).getByText('Checking')).toBeInTheDocument()
    expect(within(answeredTimelineItem as HTMLElement).getAllByRole('button')).toEqual([
      answeredActivity,
    ])
    expect(
      screen
        .queryAllByTestId('thinking-step-action')
        .some((node) => node.textContent === 'Asked 1 question')
    ).toBe(false)
  })

  it('renders a referenced artifact inside the final body, never as an activity row', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const artifact = {
      artifact_id: 'artifact-inline-1',
      kind: 'table' as const,
      title: 'Transaction preview',
      mime_type: 'application/json',
      data: { columns: [], rows: [] },
      provenance_ids: [],
      metadata: {},
    }
    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Here is the verified preview.',
          parts: [
            { type: 'artifact_ref', artifact_id: artifact.artifact_id },
            { type: 'text', text: 'Here is the verified preview.' },
          ],
          artifacts: [artifact],
          proposalGroups: [],
          toolPermissions: [],
          runTimeline: [
            {
              kind: 'final_answer',
              itemId: 'answer:artifact-run',
              text: 'Here is the verified preview.',
              status: 'completed',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    const timelineItems = container.querySelectorAll('[data-run-timeline-item]')
    expect(timelineItems).toHaveLength(1)
    expect(timelineItems[0]).toHaveAttribute('data-run-timeline-item', 'final_answer')
    expect(container.querySelector('[data-run-timeline-item="artifact"]')).not.toBeInTheDocument()
    const finalBody = timelineItems[0]?.querySelector('[data-final-answer-body]')
    expect(finalBody).toBeInTheDocument()
    expect(
      finalBody?.querySelector('[data-testid="structured-document-renderer"]')
    ).toBeInTheDocument()
    const artifactRefOccurrences = screen
      .getAllByTestId('structured-document-parts')
      .flatMap((node) => node.textContent?.match(/artifact_ref/g) ?? [])
    expect(artifactRefOccurrences).toHaveLength(1)
  })

  it('attaches an unreferenced legacy artifact inside the final body fallback', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const artifact = {
      artifact_id: 'artifact-legacy-1',
      kind: 'table' as const,
      title: 'Legacy preview',
      mime_type: 'application/json',
      data: { columns: [], rows: [] },
      provenance_ids: [],
      metadata: {},
    }
    const { container } = render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Legacy final answer.',
          parts: [{ type: 'text', text: 'Legacy final answer.' }],
          artifacts: [artifact],
          runTimeline: [
            {
              kind: 'final_answer',
              itemId: 'answer:legacy-artifact-run',
              text: 'Legacy final answer.',
              status: 'completed',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(container.querySelector('[data-run-timeline-item="artifact"]')).not.toBeInTheDocument()
    const finalBody = container.querySelector(
      '[data-run-timeline-item="final_answer"] [data-final-answer-body]'
    )
    const fallbackArtifact = finalBody?.querySelector(
      '[data-final-answer-artifact="artifact-legacy-1"]'
    )
    expect(fallbackArtifact).toBeInTheDocument()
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
    expect(screen.getByTestId('proposal-group-group-1')).toHaveTextContent('group:pending')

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
