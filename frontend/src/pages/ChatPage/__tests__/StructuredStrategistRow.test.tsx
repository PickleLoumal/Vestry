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

vi.mock('../ApprovalCard', () => ({
  ApprovalCard: ({
    approval,
    onDecision,
  }: {
    approval: { proposal_id: string; summary: string }
    onDecision?: (proposalId: string, approved: boolean) => Promise<void> | void
  }) => (
    <div data-testid={`approval-${approval.proposal_id}`}>
      <span>{approval.summary}</span>
      <button
        type="button"
        onClick={() => {
          void onDecision?.(approval.proposal_id, true)
        }}
      >
        approve {approval.proposal_id}
      </button>
    </div>
  ),
}))

vi.mock('../ToolPermissionCard', () => ({
  ToolPermissionCard: ({
    permission,
    onDecision,
  }: {
    permission: { callId: string; toolName: string; status: string }
    onDecision?: (callId: string, approved: boolean) => Promise<void> | void
  }) => (
    <div data-testid={`tool-permission-${permission.callId}`}>
      {permission.toolName}:{permission.status}
      {onDecision ? (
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
  reasoningText: 'Used 30 reasoning tokens.',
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
  approvals: [
    {
      proposal_id: 'proposal-1',
      action_type: 'create_transaction',
      summary: 'Record runway adjustment',
      details: { amount: 42 },
      impact: { cash_delta: -42 },
      status: 'pending',
      executionResult: null,
    },
  ],
  toolPermissions: [
    {
      callId: 'call-1',
      toolName: 'propose_transaction',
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
  it('exports the extracted strategist row boundary', async () => {
    await expect(import('../StructuredStrategistRow')).resolves.toHaveProperty(
      'StructuredStrategistRow'
    )
  })

  it('renders structured strategist surfaces and delegates callbacks', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')
    const onFactSelect = vi.fn()
    const onApprovalDecision = vi.fn()
    const onToolPermissionDecision = vi.fn()

    render(
      <StructuredStrategistRow
        msg={buildMessage()}
        onFactSelect={onFactSelect}
        onApprovalDecision={onApprovalDecision}
        onToolPermissionDecision={onToolPermissionDecision}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent(
      '1:true|Used 30 reasoning tokens.'
    )
    expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    expect(screen.getByTestId('formula-accordion')).toHaveTextContent('runway_math')
    expect(screen.getByTestId('reference-list')).toHaveTextContent(
      'scope:message-42|selected:none|facts:fact-1'
    )
    expect(screen.getByTestId('tool-permission-call-1')).toHaveTextContent(
      'propose_transaction:pending'
    )
    expect(screen.getByText('1 source')).toBeInTheDocument()
    expect(screen.getByTitle('example.com')).toHaveAttribute(
      'href',
      'https://example.com/runway-report'
    )

    fireEvent.click(screen.getByRole('button', { name: 'select fact' }))
    expect(onFactSelect).toHaveBeenCalledWith(42, 'fact-1')

    fireEvent.click(screen.getByRole('button', { name: 'approve proposal-1' }))
    expect(onApprovalDecision).toHaveBeenCalledWith(42, 'proposal-1', true)

    fireEvent.click(screen.getByRole('button', { name: 'allow call-1' }))
    expect(onToolPermissionDecision).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ callId: 'call-1' }),
      true
    )
  })

  it('keeps evidence hidden until the SSE stream completes', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          isLoading: true,
          sseComplete: false,
          approvals: [],
        })}
        onFactSelect={vi.fn()}
        onApprovalDecision={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveTextContent(
      '1:false|Used 30 reasoning tokens.'
    )
    expect(screen.getByTestId('structured-document-renderer')).toBeInTheDocument()
    expect(screen.queryByTestId('reference-list')).not.toBeInTheDocument()
    expect(screen.queryByTestId('formula-accordion')).not.toBeInTheDocument()
  })

  it('renders fallback markdown content when no valid parts are available', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          content: 'Analysis complete.',
          parts: [],
          facts: [],
          approvals: [],
          formulas: {},
          sources: [],
        })}
        onFactSelect={vi.fn()}
        onApprovalDecision={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.queryByTestId('structured-document-renderer')).not.toBeInTheDocument()
    expect(screen.getByTestId('markdown-fallback')).toHaveTextContent(
      'scope:message-42|Analysis complete.'
    )
  })

  it('does not expose tool permission actions for history-replayed pending cards', async () => {
    const { StructuredStrategistRow } = await import('../StructuredStrategistRow')

    render(
      <StructuredStrategistRow
        msg={buildMessage({
          sseComplete: undefined,
          toolPermissions: [
            {
              callId: '2',
              toolName: 'propose_transaction',
              arguments: { amount: 88.2 },
              decision: 'ask',
              status: 'pending',
              reason: 'Approval required.',
              matchedRule: 'requires-user-interaction',
            },
          ],
        })}
        onFactSelect={vi.fn()}
        onApprovalDecision={vi.fn()}
        onToolPermissionDecision={vi.fn()}
      />
    )

    expect(screen.getByTestId('tool-permission-2')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'allow 2' })
    ).not.toBeInTheDocument()
  })
})
