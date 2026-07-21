import type { AnswerBlock } from '@/shared/api/attribution'
import type { ArtifactPayload } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { fireEvent, render, screen } from '@testing-library/react'
import { type ReactNode, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { StructuredStrategistRow } from '../StructuredStrategistRow'
import type { ChatMessage, ProposalGroupView, ToolPermissionState } from '../types'

vi.mock('../ThinkingBlock', () => ({
  ThinkingBlock: ({
    steps,
    isComplete,
    runTimeline = [],
    renderRunItem,
    collapseOnComplete,
  }: {
    steps: unknown[]
    isComplete: boolean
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
        data-complete={String(isComplete)}
        data-collapse-on-complete={String(collapseOnComplete ?? false)}
      >
        <button type="button" onClick={() => setExpanded((value) => !value)}>
          Toggle work block
        </button>
        {steps.length}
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
                    'callId' in item ? item.callId : 'groupId' in item ? item.groupId : item.itemId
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
  ToolActivityRow: ({ step }: { step: { action: string } }) => (
    <div data-testid="tool-activity-row">{step.action}</div>
  ),
}))

vi.mock('../ToolPermissionCard', () => ({
  ToolPermissionCard: ({
    permission,
    proposalGroup,
    onDecision,
    onApproveProposalGroup,
  }: {
    permission?: ToolPermissionState
    proposalGroup?: ProposalGroupView
    onDecision?: (callId: string, approved: boolean) => Promise<void> | void
    onApproveProposalGroup?: (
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
          onClick={() => onApproveProposalGroup(42, proposalGroup.group_id, proposalGroup.version)}
        >
          approve proposal
        </button>
      ) : null}
      {permission && onDecision ? (
        <button type="button" onClick={() => onDecision(permission.callId, true)}>
          allow tool
        </button>
      ) : null}
    </div>
  ),
}))

vi.mock('../AskQuestionCard', () => ({
  ASK_USER_QUESTION_TOOL_NAME: 'ask_user_question',
}))

vi.mock('@/components/widgets', () => ({
  AttributedAnswerRenderer: ({
    answer,
    artifacts = [],
    renderProposalRef,
  }: {
    answer: { document: { plain_text: string; blocks: AnswerBlock[] } }
    artifacts?: ArtifactPayload[]
    renderProposalRef?: (groupId: string) => ReactNode
  }) => (
    <div data-testid="attributed-answer-renderer">
      <span>{answer.document.plain_text}</span>
      {answer.document.blocks.map((block) => {
        if (block.type === 'proposal_ref') {
          return (
            <div key={block.block_id} data-proposal-ref={block.group_id}>
              {renderProposalRef?.(block.group_id)}
            </div>
          )
        }
        if (block.type === 'artifact_ref') {
          const artifact = artifacts.find(
            (candidate) => candidate.artifact_id === block.artifact_id
          )
          return (
            <div key={block.block_id} data-artifact-ref={block.artifact_id}>
              {artifact?.title ?? block.artifact_id}
            </div>
          )
        }
        return null
      })}
    </div>
  ),
  FormulaAccordion: ({ formulas }: { formulas: Record<string, string> }) => (
    <div data-testid="formula-accordion">{Object.keys(formulas).join(',')}</div>
  ),
}))

const answerWithBlocks = (text: string, extraBlocks: AnswerBlock[] = []) => {
  const answer = attributedAnswerFixture(text)
  return {
    document: {
      ...answer.document,
      blocks: [...answer.document.blocks, ...extraBlocks],
    },
    attribution: answer.attribution,
  }
}

const proposalGroup = (overrides: Partial<ProposalGroupView> = {}): ProposalGroupView => ({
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
  ...overrides,
})

const toolPermission = (overrides: Partial<ToolPermissionState> = {}): ToolPermissionState => ({
  callId: 'call-1',
  toolName: 'delete_transaction',
  arguments: { amount: 42 },
  decision: 'ask',
  status: 'pending',
  reason: 'Approval required.',
  matchedRule: 'requires-user-interaction',
  ...overrides,
})

const buildMessage = (overrides: Partial<ChatMessage> = {}): ChatMessage => {
  const answer = answerWithBlocks('Structured answer')
  return {
    id: 42,
    role: 'strategist',
    content: answer.document.plain_text,
    timestamp: '10:00:00',
    interactionId: 'run-1',
    isLoading: false,
    sseComplete: true,
    thinkingSteps: [],
    thinkingStartTime: 1000,
    runTimeline: [],
    document: answer.document,
    attribution: answer.attribution,
    artifacts: [],
    proposalGroups: [],
    toolPermissions: [],
    usage: null,
    durationMs: 12,
    ...overrides,
  }
}

const renderRow = (
  msg: ChatMessage,
  overrides: Partial<React.ComponentProps<typeof StructuredStrategistRow>> = {}
) => {
  const onToolPermissionDecision = vi.fn()
  const result = render(
    <StructuredStrategistRow
      msg={msg}
      onToolPermissionDecision={onToolPermissionDecision}
      showLogo={false}
      {...overrides}
    />
  )
  return { ...result, onToolPermissionDecision }
}

describe('StructuredStrategistRow', () => {
  it('renders the typed answer through AttributedAnswerRenderer', () => {
    const { container } = renderRow(buildMessage())

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveTextContent('Structured answer')
    expect(container.querySelector('[data-answer-surface="canonical"]')).toBeInTheDocument()
  })

  it('keeps live work activity visible while the typed answer is pending', () => {
    renderRow(
      buildMessage({
        isLoading: true,
        sseComplete: false,
        content: '',
        document: null,
        attribution: null,
        thinkingSteps: [
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Updated onboarding draft',
          },
        ],
      })
    )

    expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'false')
    expect(screen.queryByTestId('attributed-answer-renderer')).not.toBeInTheDocument()
  })

  it('keeps pre-model work rows when model reasoning starts', () => {
    const { container } = renderRow(
      buildMessage({
        isLoading: true,
        sseComplete: false,
        content: '',
        document: null,
        attribution: null,
        runTimeline: [
          {
            kind: 'work_activity',
            itemId: 'work:run-1:reviewing-context',
            activityKey: 'reviewing_context',
            status: 'completed',
            durationMs: 120,
            metadata: { item_count: 12 },
          },
          {
            kind: 'thinking',
            itemId: 'thinking-1',
            text: 'I should compare recent spending.',
            status: 'completed',
            durationMs: 200,
          },
        ],
      })
    )

    expect(container.querySelector('[data-run-timeline-item="work_activity"]')).toHaveTextContent(
      'Reviewed 12 relevant items'
    )
    expect(container.querySelector('[data-run-timeline-item="thinking"]')).toBeInTheDocument()
  })

  it('renders the live answer preview in the existing final-answer region', () => {
    const { container } = renderRow(
      buildMessage({
        isLoading: true,
        sseComplete: false,
        content: '',
        answerPreview: '**Live** answer',
        document: null,
        attribution: null,
      })
    )

    expect(container.querySelector('[data-final-answer-body]')).toHaveTextContent('Live answer')
    expect(container.querySelector('[data-answer-surface="preview"]')).toBeInTheDocument()
    expect(container.querySelector('[data-answer-preview]')).toBeInTheDocument()
    expect(screen.queryByTestId('attributed-answer-renderer')).not.toBeInTheDocument()
  })

  it('renders commentary and tool activity in stream order before the final answer', () => {
    const answer = answerWithBlocks('Final answer')
    const { container } = renderRow(
      buildMessage({
        ...answer,
        content: answer.document.plain_text,
        runTimeline: [
          {
            kind: 'commentary',
            itemId: 'comment-1',
            phase: 'commentary',
            text: 'Checking your ledger.',
            status: 'completed',
          },
          {
            kind: 'tool',
            callId: 'call-ledger',
            toolName: 'ledger_read',
            step: { type: 'log', agent: 'orchestrator', action: 'Read ledger' },
          },
          { kind: 'final_answer', itemId: 'answer-1', text: 'Final answer', status: 'completed' },
        ],
      })
    )

    const text = container.textContent ?? ''
    expect(text.indexOf('Checking your ledger.')).toBeLessThan(text.indexOf('Read ledger'))
    expect(text.indexOf('Read ledger')).toBeLessThan(text.indexOf('Final answer'))
  })

  it('anchors a permission card at its timeline position and delegates the decision', () => {
    const pending = toolPermission()
    const onToolPermissionDecision = vi.fn()
    renderRow(
      buildMessage({
        toolPermissions: [pending],
        runTimeline: [{ kind: 'permission', callId: pending.callId, permission: pending }],
      }),
      { onToolPermissionDecision }
    )

    expect(screen.getByTestId('tool-permission-call-1')).toHaveTextContent(
      'delete_transaction:pending'
    )
    fireEvent.click(screen.getByRole('button', { name: 'allow tool' }))
    expect(onToolPermissionDecision).toHaveBeenCalledWith(42, pending, true)
  })

  it('renders a proposal card only at its proposal_ref block', () => {
    const group = proposalGroup()
    const answer = answerWithBlocks('Review this proposal.', [
      { type: 'proposal_ref', block_id: 'proposal-block', group_id: group.group_id },
    ])
    renderRow(
      buildMessage({
        ...answer,
        content: answer.document.plain_text,
        proposalGroups: [group],
      })
    )

    expect(screen.getByTestId('proposal-group-group-1')).toHaveTextContent('group:pending')
    expect(document.querySelector('[data-proposal-ref="group-1"]')).toContainElement(
      screen.getByTestId('proposal-group-group-1')
    )
  })

  it('delegates proposal actions from an attributed proposal block', () => {
    const group = proposalGroup()
    const answer = answerWithBlocks('Review this proposal.', [
      { type: 'proposal_ref', block_id: 'proposal-block', group_id: group.group_id },
    ])
    const onApproveProposalGroup = vi.fn()
    renderRow(
      buildMessage({
        ...answer,
        content: answer.document.plain_text,
        proposalGroups: [group],
      }),
      { onApproveProposalGroup }
    )

    fireEvent.click(screen.getByRole('button', { name: 'approve proposal' }))
    expect(onApproveProposalGroup).toHaveBeenCalledWith(42, 'group-1', 3)
  })

  it('renders a referenced artifact inside the typed answer body', () => {
    const artifact: ArtifactPayload = {
      artifact_id: 'artifact-1',
      kind: 'table',
      title: 'Runway schedule',
      mime_type: 'application/json',
      data: { rows: [] },
      source_ids: [],
      metadata: {},
    }
    const answer = answerWithBlocks('See the schedule.', [
      { type: 'artifact_ref', block_id: 'artifact-block', artifact_id: artifact.artifact_id },
    ])
    renderRow(
      buildMessage({
        ...answer,
        content: answer.document.plain_text,
        artifacts: [artifact],
      })
    )

    expect(document.querySelector('[data-artifact-ref="artifact-1"]')).toHaveTextContent(
      'Runway schedule'
    )
  })

  it('shows an unanchored pending permission after the answer while a run is active', () => {
    const pending = toolPermission()
    renderRow(
      buildMessage({
        isLoading: true,
        sseComplete: false,
        toolPermissions: [pending],
      })
    )

    expect(screen.getByTestId('tool-permission-call-1')).toBeInTheDocument()
  })

  it('hides resolved permission echoes that carry no request arguments', () => {
    renderRow(
      buildMessage({
        toolPermissions: [toolPermission({ arguments: {}, decision: 'allow', status: 'allowed' })],
      })
    )

    expect(screen.queryByTestId('tool-permission-call-1')).not.toBeInTheDocument()
  })

  it('renders a terminal error without accepting untyped answer text as a narrative', () => {
    renderRow(
      buildMessage({
        content: 'Error: Provider failed.',
        document: null,
        attribution: null,
      })
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Error: Provider failed.')
    expect(screen.queryByTestId('attributed-answer-renderer')).not.toBeInTheDocument()
  })

  it('delegates persisted feedback and regeneration controls', () => {
    const onFeedback = vi.fn()
    const onRegenerate = vi.fn()
    renderRow(buildMessage(), { onFeedback, onRegenerate })

    fireEvent.click(screen.getByRole('button', { name: 'like response' }))
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate response' }))

    expect(onFeedback).toHaveBeenCalledWith(42, 'up')
    expect(onRegenerate).toHaveBeenCalledWith(42)
  })

  it('omits the empty message actions menu', () => {
    renderRow(buildMessage())

    expect(screen.queryByRole('button', { name: 'More options' })).not.toBeInTheDocument()
    expect(screen.queryByText('No extra actions for this message.')).not.toBeInTheDocument()
  })
})
