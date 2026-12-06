import type { PostHocVerificationRecord } from '@/shared/api/posthocVerification'
import type { ArtifactPayload } from '@/shared/api/streaming'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { type AnswerBlock, parseAttributedAnswer } from '@vestry/runtime-contracts'
import moneyFixture from '@/components/widgets/__fixtures__/money-presentation.json'
import { type ReactNode, useState } from 'react'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StructuredStrategistRow } from '../StructuredStrategistRow'
import type { RunTimelineRenderContext } from '../RunActivityTimeline'
import type { ChatMessage, ProposalGroupView, ToolPermissionState } from '../types'

const customFetchMock = vi.hoisted(() => vi.fn())
const copyTextMock = vi.hoisted(() => vi.fn().mockResolvedValue(undefined))
vi.mock('../clipboard', () => ({ copyTextToClipboard: copyTextMock }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: customFetchMock }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'actor' } }),
}))
vi.mock('@/hooks/useMemoryFiles', () => ({
  useMemoryWiki: () => ({
    data: { pages: [{ id: 'projects/research', title: 'Research project' }] },
  }),
}))

vi.mock('../ThinkingBlock', () => ({
  webSearchActivityAction: (item: { status: string }) =>
    item.status === 'started' ? 'Searching the web' : 'Searched the web',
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
      item: Exclude<NonNullable<ChatMessage['runTimeline']>[number], { kind: 'commentary' | 'reasoning_summary' }>,
      context: RunTimelineRenderContext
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
            {runTimeline.filter(item => item.kind !== 'reasoning_summary').map((item) => (
              <div
                key={
                  'callId' in item ? item.callId : 'groupId' in item ? item.groupId : item.itemId
                }
                data-run-timeline-item={item.kind}
              >
                {item.kind === 'commentary'
                  ? item.text
                  : renderRunItem?.(item, {
                      isActive: false,
                      timelineActive: !isComplete,
                      matchingTool:
                        'callId' in item
                          ? runTimeline.find(
                              (
                                candidate
                              ): candidate is Extract<typeof candidate, { kind: 'tool' }> =>
                                candidate.kind === 'tool' && candidate.callId === item.callId
                            )
                          : undefined,
                    })}
              </div>
            ))}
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
    categoryRowsOnly,
    hideDetails,
    onDecision,
    onApproveProposalGroup,
  }: {
    permission?: ToolPermissionState
    proposalGroup?: ProposalGroupView
    categoryRowsOnly?: boolean
    hideDetails?: boolean
    onDecision?: (callId: string, approved: boolean) => Promise<void> | void
    onApproveProposalGroup?: (
      messageId: number,
      groupId: string,
      version: number
    ) => Promise<void> | void
  }) => (
    <div
      data-category-rows-only={categoryRowsOnly || undefined}
      data-hide-details={hideDetails || undefined}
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
  pendingAnswerItemId: (messageId: number) => `pending:${messageId}`,
  isPendingAnswerItemId: (itemId: string) => itemId.startsWith('pending:'),
  AttributedAnswerRenderer: ({
    source,
    artifacts = [],
    renderProposalRef,
    postHocVerification,
    postHocVerificationPending,
  }: {
    source:
      | { kind: 'preview'; itemId: string; markdown: string }
      | {
          kind: 'canonical'
          itemId: string
          document: { plain_text: string; blocks: AnswerBlock[] }
        }
    artifacts?: ArtifactPayload[]
    renderProposalRef?: (groupId: string) => ReactNode
    postHocVerification?: { status: string } | null
    postHocVerificationPending?: boolean
  }) => {
    const document = source.kind === 'canonical' ? source.document : null
    const text = source.kind === 'canonical' ? source.document.plain_text : source.markdown
    if (source.kind === 'preview' && text.length === 0 && source.itemId.startsWith('pending:')) {
      return null
    }
    return (
      <article
        data-testid="attributed-answer-renderer"
        data-answer-item={source.itemId}
        data-answer-source={source.kind}
        data-answer-document={document ? 'document-1' : undefined}
        data-posthoc-status={postHocVerification?.status ?? 'none'}
        data-posthoc-pending={String(postHocVerificationPending ?? false)}
      >
        <span>{text}</span>
        {(document?.blocks ?? []).map((block) => {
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
                {artifact?.name ?? block.artifact_id}
              </div>
            )
          }
          return null
        })}
      </article>
    )
  },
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
        payload: {
          description: 'Record runway adjustment',
          amount: 42,
          currency: 'HKD',
        },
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
    streamComplete: true,
    answerItemId: 'answer-1',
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
  beforeEach(() => customFetchMock.mockReset())
  afterEach(() => vi.useRealTimers())

  it('keeps memory sources out of the message footer', () => {
    const msg = buildMessage({
      memoryCitation: {
        entries: [
          {
            path: 'knowledge/projects/research.md',
            line_start: 12,
            line_end: 16,
            note: 'Research project',
          },
        ],
        rollout_ids: [],
      },
    })
    render(
      <MemoryRouter>
        <StructuredStrategistRow msg={msg} onToolPermissionDecision={vi.fn()} showLogo={false} />
      </MemoryRouter>
    )
    expect(screen.queryByRole('link', { name: 'Research project' })).not.toBeInTheDocument()
    expect(screen.queryByText('Sources')).not.toBeInTheDocument()
  })

  it('keeps original chat sources out of the footer without fetching their titles', () => {
    customFetchMock.mockResolvedValue({
      titles: { 'past-thread': '挪威旅行与储蓄率' },
    })
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const msg = buildMessage({
      memoryCitation: { entries: [], rollout_ids: ['past-thread'] },
    })
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <StructuredStrategistRow msg={msg} onToolPermissionDecision={vi.fn()} showLogo={false} />
        </QueryClientProvider>
      </MemoryRouter>
    )
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(customFetchMock).not.toHaveBeenCalled()
    client.clear()
  })

  it('renders the typed answer through AttributedAnswerRenderer', () => {
    const { container } = renderRow(buildMessage())

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveTextContent('Structured answer')
    expect(container.querySelector('[data-answer-surface="canonical"]')).toBeInTheDocument()
  })

  it('keeps one answer article mounted from empty start through canonical attribution', () => {
    const onToolPermissionDecision = vi.fn()
    const streamingMessage = buildMessage({
      content: '',
      document: null,
      attribution: null,
      isLoading: true,
      streamComplete: false,
    })
    const { container, rerender } = render(
      <StructuredStrategistRow
        msg={streamingMessage}
        onToolPermissionDecision={onToolPermissionDecision}
        showLogo={false}
      />
    )
    const article = container.querySelector('[data-final-answer-body] article')
    expect(article).toHaveAttribute('data-answer-source', 'preview')

    rerender(
      <StructuredStrategistRow
        msg={{ ...streamingMessage, content: 'Streaming answer' }}
        onToolPermissionDecision={onToolPermissionDecision}
        showLogo={false}
      />
    )

    expect(container.querySelector('[data-final-answer-body] article')).toBe(article)
    expect(article).toHaveTextContent('Streaming answer')

    rerender(
      <StructuredStrategistRow
        msg={buildMessage()}
        onToolPermissionDecision={onToolPermissionDecision}
        showLogo={false}
      />
    )

    expect(container.querySelector('[data-final-answer-body] article')).toBe(article)
    expect(article).toHaveAttribute('data-answer-document')
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
  })

  it('renders a persisted post-hoc verification without refetching the history row', () => {
    const answer = answerWithBlocks('Structured answer')
    const verification = {
      result: {
        schemaVersion: 2,
        verificationId: 'verification-1',
        interactionId: 'run-1',
        graphId: answer.attribution.graph_id,
        graphHash: answer.attribution.graph_hash,
        runId: answer.attribution.run_id,
        sessionId: answer.attribution.session_id,
        documentId: answer.document.document_id,
        documentRevision: answer.document.revision,
        algorithmVersion: 'snapshot-source-v4',
        inputDigest: 'd'.repeat(64),
        status: 'passed',
        generatedConfidence: 0.8,
        verifiedConfidence: 1,
        checkedCitationCount: 1,
        checkedNumericEvidenceCount: 1,
        citations: [],
        evidence: [],
      },
      verifiedAt: '2026-07-22T00:00:00Z',
    } satisfies PostHocVerificationRecord

    renderRow(buildMessage({ ...answer, postHocVerification: verification }))

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveAttribute(
      'data-posthoc-status',
      'passed'
    )
    expect(customFetchMock).not.toHaveBeenCalled()
  })

  it('replays the full verification wave when a hydrated Verified message is clicked', () => {
    vi.useFakeTimers()
    const answer = answerWithBlocks('Available cash is HKD 40,000.')
    answer.attribution.evidence = [
      {
        evidence_id: 'ev-cash',
        display_value: 'HKD 40,000',
        quantity: { decimal_value: '40000' },
      } as (typeof answer.attribution.evidence)[number],
    ]
    answer.attribution.edges = [
      {
        edge_id: 'edge-cash',
        bindings: [{ evidence_id: 'ev-cash', value_mention_ids: ['m-cash'] }],
      } as (typeof answer.attribution.edges)[number],
    ]
    answer.attribution.citation_groups = []
    const verification = {
      result: {
        schemaVersion: 2,
        verificationId: 'verification-1',
        interactionId: 'run-1',
        graphId: answer.attribution.graph_id,
        graphHash: answer.attribution.graph_hash,
        runId: answer.attribution.run_id,
        sessionId: answer.attribution.session_id,
        documentId: answer.document.document_id,
        documentRevision: answer.document.revision,
        algorithmVersion: 'snapshot-source-v4',
        inputDigest: 'd'.repeat(64),
        status: 'passed',
        generatedConfidence: 1,
        verifiedConfidence: 1,
        checkedCitationCount: 1,
        checkedNumericEvidenceCount: 1,
        citations: [],
        evidence: [],
      },
      verifiedAt: '2026-07-22T00:00:00Z',
    } satisfies PostHocVerificationRecord
    customFetchMock.mockResolvedValue({
      result: {
        schema_version: 2,
        verification_id: 'verification-2',
        interaction_id: 'run-1',
        graph_id: answer.attribution.graph_id,
        graph_hash: answer.attribution.graph_hash,
        run_id: answer.attribution.run_id,
        session_id: answer.attribution.session_id,
        document_id: answer.document.document_id,
        document_revision: answer.document.revision,
        algorithm_version: 'snapshot-source-v4',
        input_digest: 'e'.repeat(64),
        status: 'passed',
        generated_confidence: 1,
        verified_confidence: 1,
        checked_citation_count: 1,
        checked_numeric_evidence_count: 1,
        citations: [],
        evidence: [],
      },
      verified_at: '2026-07-22T00:01:00Z',
    })

    renderRow(buildMessage({ ...answer, postHocVerification: verification }))
    fireEvent.click(screen.getByRole('button', { name: 'Verify cited numbers' }))

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveAttribute(
      'data-posthoc-pending',
      'true'
    )
  })

  it('keeps live work activity visible while the typed answer is pending', () => {
    renderRow(
      buildMessage({
        answerItemId: undefined,
        isLoading: true,
        streamComplete: false,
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

  it('finishes and collapses the work block when the canonical answer arrives before the terminal', () => {
    const answer = answerWithBlocks('Canonical answer')

    renderRow(
      buildMessage({
        ...answer,
        isLoading: true,
        streamComplete: false,
        runTimeline: [
          {
            kind: 'work_activity',
            itemId: 'work:run-1:starting-analysis',
            activityKey: 'starting_analysis',
            status: 'completed',
            metadata: {},
          },
        ],
      })
    )

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveTextContent('Canonical answer')
    expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'true')
    expect(screen.getByTestId('thinking-block')).toHaveAttribute(
      'data-collapse-on-complete',
      'true'
    )
    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
  })

  it('preserves a user-collapsed Work block while a provisional final answer streams', () => {
    const onToolPermissionDecision = vi.fn()
    const activeMessage = buildMessage({
      answerItemId: undefined,
      content: '',
      document: null,
      attribution: null,
      isLoading: true,
      streamComplete: false,
      runTimeline: [
        {
          kind: 'work_activity',
          itemId: 'work:run-1:starting-analysis',
          activityKey: 'starting_analysis',
          status: 'completed',
          metadata: {},
        },
      ],
    })
    const { rerender } = render(
      <StructuredStrategistRow
        msg={activeMessage}
        onToolPermissionDecision={onToolPermissionDecision}
        showLogo={false}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Toggle work block' }))
    expect(screen.queryByTestId('tool-activity-row')).not.toBeInTheDocument()

    rerender(
      <StructuredStrategistRow
        msg={{
          ...activeMessage,
          answerItemId: 'answer-1',
          content: 'Streaming answer',
        }}
        onToolPermissionDecision={onToolPermissionDecision}
        showLogo={false}
      />
    )

    expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'false')
    expect(screen.queryByTestId('tool-activity-row')).not.toBeInTheDocument()
    expect(screen.getByTestId('attributed-answer-renderer')).toHaveTextContent('Streaming answer')
  })

  it('uses the existing work row for evidence checking while the final answer is withheld', () => {
    const { container } = renderRow(buildMessage({
      answerItemId: undefined,
      isLoading: true,
      streamComplete: false,
      content: '',
      document: null,
      attribution: null,
      runTimeline: [{
        kind: 'work_activity',
        itemId: 'work:run-1:checking-evidence',
        activityKey: 'checking_evidence',
        status: 'started',
        metadata: {},
      }],
    }))
    expect(container.querySelector('[data-run-timeline-item="work_activity"]')).toHaveTextContent('Checking evidence')
    expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'false')
    expect(screen.queryByTestId('attributed-answer-renderer')).not.toBeInTheDocument()
  })

  it('keeps the reasoning text out of generic work rows', () => {
    const { container } = renderRow(
      buildMessage({
        isLoading: true,
        streamComplete: false,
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
            kind: 'reasoning_summary',
            itemId: 'summary-1',
            completedAtMs: null,
          },
        ],
      })
    )

    expect(screen.queryByTestId('tool-activity-row')).not.toBeInTheDocument()
    expect(container.querySelector('[data-run-timeline-item="reasoning_summary"]')).toBeNull()
  })

  it.each(['automatic', 'manual'] as const)(
    'shows the %s compaction lifecycle as one Working row',
    (source) => {
      const itemId = 'context-compaction:run-1:cw_1'
      const message = (status: 'started' | 'completed') => buildMessage({
        isLoading: true,
        streamComplete: false,
        content: '',
        document: null,
        attribution: null,
        answerItemId: undefined,
        runTimeline: [{ kind: 'context_compaction', itemId, source, status }],
      })
      const { container, rerender } = renderRow(message('started'))
      const row = container.querySelector('[data-run-timeline-item="context_compaction"]')
      expect(row).toHaveTextContent('Compacting context')
      const icon = row?.querySelector('svg')
      expect(icon).toHaveAttribute('viewBox', '0 0 16 16')
      expect(row?.querySelector('.vestry-status-ink-live')).toHaveTextContent('Compacting context')
      expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'false')
      rerender(<StructuredStrategistRow msg={message('completed')} />)
      expect(container.querySelector('[data-run-timeline-item="context_compaction"]')).toBe(row)
      expect(row).toHaveTextContent(source === 'automatic' ? 'Context automatically compacted' : 'Context compacted')
      expect(row?.querySelector('svg')).toBe(icon)
      expect(row?.querySelector('.vestry-status-ink-live')).toBeNull()
      expect(screen.getByTestId('thinking-block')).toHaveAttribute('data-complete', 'false')
    }
  )

  it('renders a failed context compaction as an independent terminal item', () => {
    const { container } = renderRow(
      buildMessage({
        isLoading: true,
        streamComplete: false,
        runTimeline: [
          {
            kind: 'context_compaction',
            itemId: 'context-compaction:run-1:cw_1',
            status: 'failed',
            source: 'automatic',
          },
        ],
      })
    )

    expect(
      container.querySelector('[data-run-timeline-item="context_compaction"]')
    ).toHaveTextContent('Could not compact context')
  })

  it('renders the live canonical agent message in the final-answer region', () => {
    const { container } = renderRow(
      buildMessage({
        isLoading: true,
        streamComplete: false,
        content: '**Live** answer',
        document: null,
        attribution: null,
      })
    )

    expect(container.querySelector('[data-final-answer-body]')).toHaveTextContent('**Live** answer')
    expect(container.querySelector('[data-final-answer-body]')).toHaveClass('vestry-chat-markdown')
    expect(container.querySelector('[data-answer-surface="preview"]')).toBeInTheDocument()
    expect(screen.getByTestId('attributed-answer-renderer')).toHaveAttribute(
      'data-answer-source',
      'preview'
    )
  })

  it('preserves canonical commentary and work boundaries before the final answer', () => {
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
            completedAtMs: 1,
          },
          {
            kind: 'tool',
            callId: 'call-ledger-1',
            toolName: 'ledger_read',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Read ledger accounts',
            },
          },
          {
            kind: 'commentary',
            itemId: 'comment-2',
            phase: 'commentary',
            text: 'Now I will compare recent transactions.',
            completedAtMs: 2,
          },
          {
            kind: 'tool',
            callId: 'call-ledger-2',
            toolName: 'transaction_read',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Read recent transactions',
            },
          },
        ],
      })
    )

    const text = container.textContent ?? ''
    expect(text.indexOf('Checking your ledger.')).toBeLessThan(text.indexOf('Read ledger accounts'))
    expect(text.indexOf('Read ledger accounts')).toBeLessThan(
      text.indexOf('Now I will compare recent transactions.')
    )
    expect(text.indexOf('Now I will compare recent transactions.')).toBeLessThan(
      text.indexOf('Read recent transactions')
    )
    expect(text.indexOf('Read recent transactions')).toBeLessThan(text.indexOf('Final answer'))
  })

  it('keeps commentary inside the unified Work disclosure', () => {
    renderRow(
      buildMessage({
        runTimeline: [
          {
            kind: 'tool',
            callId: 'call-ledger',
            toolName: 'ledger_read',
            step: { type: 'log', agent: 'orchestrator', action: 'Read ledger' },
          },
          {
            kind: 'commentary',
            itemId: 'comment-1',
            phase: 'commentary',
            text: 'The ledger is reconciled.',
            completedAtMs: 1,
          },
        ],
      })
    )

    fireEvent.click(screen.getByRole('button', { name: 'Toggle work block' }))

    expect(screen.queryByText('Read ledger')).not.toBeInTheDocument()
    expect(screen.queryByText('The ledger is reconciled.')).not.toBeInTheDocument()
  })

  it('renders timeline permissions as compact work events', () => {
    const pending = toolPermission()
    renderRow(
      buildMessage({
        toolPermissions: [pending],
        runTimeline: [{ kind: 'permission', callId: pending.callId, permission: pending }],
      })
    )

    expect(screen.queryByTestId('tool-permission-call-1')).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-activity-row')).toHaveTextContent(
      'Authorizing Delete transaction'
    )
  })

  it('hides the legacy answered-question row when the canonical clarification result exists', () => {
    const answeredQuestion = toolPermission({
      callId: 'call-question-1',
      toolName: 'ask_user_question',
      decision: 'allow',
      status: 'allowed',
      arguments: {
        questions: [{ question_id: 'direction', question: '继续哪个方向？' }],
        answers: { direction: '核对上海期间漏记' },
      },
    })
    renderRow(
      buildMessage({
        runTimeline: [
          {
            kind: 'ask_question',
            callId: answeredQuestion.callId,
            permission: answeredQuestion,
          },
          {
            kind: 'tool',
            callId: answeredQuestion.callId,
            toolName: 'ask_user_question',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Completed Clarification',
            },
            display: {
              schema_version: 2,
              user_facing_name: 'Clarification',
              group: 'chat',
              capability_kind: 'action',
              interaction_kind: 'question',
              activity_surface: 'work',
              result_surface: 'interaction',
              collapse_kind: 'default',
              result_kind: 'table',
              transparent_wrapper: false,
              render_grouped: false,
              hidden: false,
              state: 'success',
              label: null,
              tag: null,
              artifact_ref: null,
            },
            details: {
              status: 'success',
              output: {
                kind: 'ask_user_question_result',
                answer_records: [
                  {
                    question_id: 'direction',
                    question: '继续哪个方向？',
                    answer: '核对上海期间漏记',
                  },
                ],
              },
            },
          },
        ],
      })
    )

    expect(screen.queryByText('Asked 1 question')).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-activity-row')).toHaveTextContent('Completed Clarification')
  })

  it('renders a proposal card only at its proposal_ref block', () => {
    const group = proposalGroup()
    const answer = answerWithBlocks('Review this proposal.', [
      {
        type: 'proposal_ref',
        block_id: 'proposal-block',
        group_id: group.group_id,
      },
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

  it('places one combined CSV after the entire reply instead of after each proposal', () => {
    const first = proposalGroup()
    const second = proposalGroup({
      group_id: 'group-2',
      items: first.items.map((item) => ({ ...item, item_id: 'item-2' })),
    })
    const answer = answerWithBlocks('Review both proposals.', [
      { type: 'proposal_ref', block_id: 'first', group_id: first.group_id },
      { type: 'proposal_ref', block_id: 'second', group_id: second.group_id },
    ])
    const { container } = renderRow(buildMessage({ ...answer, proposalGroups: [first, second] }))
    const attachment = container.querySelector('[data-reply-csv]')!
    expect(container.querySelectorAll('[data-reply-csv]')).toHaveLength(1)
    expect(within(attachment as HTMLElement).getByText('CSV')).toBeInTheDocument()
    const body = container.querySelector('[data-final-answer-body]')!
    expect(body.contains(attachment)).toBe(false)
    expect(body.compareDocumentPosition(attachment) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(container.querySelector('[data-proposal-ref="group-1"]')).not.toContainElement(
      attachment as HTMLElement
    )
    expect(container.querySelector('[data-proposal-ref="group-2"]')).not.toContainElement(
      attachment as HTMLElement
    )
  })

  it('delegates proposal actions from an attributed proposal block', () => {
    const group = proposalGroup()
    const answer = answerWithBlocks('Review this proposal.', [
      {
        type: 'proposal_ref',
        block_id: 'proposal-block',
        group_id: group.group_id,
      },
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

  it('combines referenced categories in one card while preserving group identity and latest versions', () => {
    const first = proposalGroup({
      kind: 'category_change',
      group_id: 'category-1',
    })
    const second = proposalGroup({
      kind: 'category_change',
      group_id: 'category-2',
      version: 8,
    })
    const transaction = proposalGroup()
    const unreferenced = proposalGroup({
      kind: 'category_change',
      group_id: 'unreferenced',
    })
    const answer = answerWithBlocks('Review these categories.', [
      {
        type: 'proposal_ref',
        block_id: 'category-first',
        group_id: first.group_id,
      },
      {
        type: 'proposal_ref',
        block_id: 'category-second',
        group_id: second.group_id,
      },
      {
        type: 'proposal_ref',
        block_id: 'transaction',
        group_id: transaction.group_id,
      },
    ])
    const approve = vi.fn()
    renderRow(
      buildMessage({
        ...answer,
        proposalGroups: [second, unreferenced, first, transaction],
        runTimeline: [
          {
            kind: 'proposal',
            groupId: second.group_id,
            proposalGroup: { ...second, version: 2 },
          },
        ],
      }),
      { onApproveProposalGroup: approve }
    )

    const cards = document.querySelectorAll('[data-category-proposal-card]')
    expect(cards).toHaveLength(1)
    const firstRow = screen.getByTestId('proposal-group-category-1')
    const secondRow = screen.getByTestId('proposal-group-category-2')
    expect(cards[0]).toContainElement(firstRow)
    expect(cards[0]).toContainElement(secondRow)
    expect(firstRow).toHaveAttribute('data-category-rows-only', 'true')
    expect(secondRow).toHaveAttribute('data-category-rows-only', 'true')
    expect(cards[0]).not.toContainElement(screen.getByTestId('proposal-group-group-1'))
    expect(screen.queryByTestId('proposal-group-unreferenced')).not.toBeInTheDocument()
    expect(document.querySelector('[data-proposal-ref="category-2"]')).toBeEmptyDOMElement()
    fireEvent.click(within(firstRow).getByRole('button', { name: 'approve proposal' }))
    fireEvent.click(within(secondRow).getByRole('button', { name: 'approve proposal' }))
    expect(approve.mock.calls).toEqual([
      [42, 'category-1', 3],
      [42, 'category-2', 8],
    ])
  })

  it.each(['category_change', 'account_reconciliation'])(
    'keeps %s cards separated when the answer explains them individually',
    (kind) => {
      const first = proposalGroup({ group_id: 'first', kind })
      const second = proposalGroup({ group_id: 'second', kind })
      const explanation = attributedAnswerFixture('This account needs a separate explanation.')
      const answer = answerWithBlocks('Review.', [
        { type: 'proposal_ref', block_id: 'first-ref', group_id: first.group_id },
        ...explanation.document.blocks,
        { type: 'proposal_ref', block_id: 'second-ref', group_id: second.group_id },
      ])
      render(
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter>
            <StructuredStrategistRow
              msg={buildMessage({ ...answer, proposalGroups: [first, second] })}
              onToolPermissionDecision={vi.fn()}
              showLogo={false}
            />
          </MemoryRouter>
        </QueryClientProvider>
      )
      expect(document.querySelector('[data-proposal-ref="first"]')).toContainElement(
        screen.getByTestId('proposal-group-first')
      )
      expect(document.querySelector('[data-proposal-ref="second"]')).toContainElement(
        screen.getByTestId('proposal-group-second')
      )
      expect(document.querySelectorAll(kind === 'category_change'
        ? '[data-category-proposal-card]' : '[data-reconciliation-proposal-stack]')).toHaveLength(2)
    }
  )

  it('stacks referenced reconciliation groups in answer order without merging approval identities', () => {
    const accountGroup = (id: string, name: string, status = 'pending') => {
      const group = proposalGroup({ group_id: id, kind: 'account_reconciliation', status })
      group.items[0] = {
        ...group.items[0],
        action_type: 'reconcile_account_balance',
        current_revision: {
          ...group.items[0].current_revision,
          details: {
            account_id: id,
            account_name: name,
            currency: 'CNY',
            balance_before: '100.00',
            target_balance: '110.00',
            difference_amount: '10.00',
            transaction_date: '2026-10-13',
          },
        },
      }
      return group
    }
    const first = accountGroup('reconcile-1', 'WeChat', 'approved')
    const second = { ...accountGroup('reconcile-2', 'Octopus'), version: 8 }
    const unreferenced = accountGroup('unreferenced', 'Other account')
    const transaction = proposalGroup()
    const answer = answerWithBlocks(
      'Account balances.',
      [first, second, transaction].map((group) => ({
        type: 'proposal_ref' as const,
        block_id: group.group_id,
        group_id: group.group_id,
      }))
    )
    const approve = vi.fn()
    const { container } = render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter>
          <StructuredStrategistRow
            msg={buildMessage({
              ...answer,
              proposalGroups: [second, unreferenced, transaction, first],
              runTimeline: [
                {
                  kind: 'proposal',
                  groupId: second.group_id,
                  proposalGroup: { ...second, version: 2 },
                },
              ],
            })}
            onToolPermissionDecision={vi.fn()}
            onApproveProposalGroup={approve}
            showLogo={false}
          />
        </MemoryRouter>
      </QueryClientProvider>
    )
    expect(container.querySelectorAll('[data-reconciliation-proposal-stack]')).toHaveLength(1)
    const firstRef = container.querySelector('[data-proposal-ref="reconcile-1"]') as HTMLElement
    const secondRef = container.querySelector('[data-proposal-ref="reconcile-2"]') as HTMLElement
    expect(firstRef.querySelector('[data-reconciliation-proposal-stack]')).not.toBeNull()
    expect(secondRef).toBeEmptyDOMElement()
    expect(screen.getByRole('status', { name: 'Approved' }).closest('header')).toHaveTextContent(
      'WeChat'
    )
    fireEvent.pointerEnter(firstRef.querySelector('[data-expanded]') as HTMLElement)
    expect(screen.getAllByRole('region', { name: 'Account reconciliation details' })).toHaveLength(
      2
    )
    expect(screen.queryByText('Other account')).not.toBeInTheDocument()
    for (const id of [first.group_id, second.group_id]) {
      const controller = screen.getByTestId(`proposal-group-${id}`)
      expect(controller).toHaveAttribute('data-hide-details', 'true')
      fireEvent.click(within(controller).getByRole('button', { name: 'approve proposal' }))
    }
    expect(approve.mock.calls).toEqual([
      [42, first.group_id, 3],
      [42, second.group_id, 8],
    ])
    expect(screen.getByTestId('proposal-group-group-1')).not.toHaveAttribute('data-hide-details')
  })

  it('renders a referenced artifact inside the typed answer body', () => {
    const artifact: ArtifactPayload = {
      schema_version: 2,
      artifact_id: 'artifact-1',
      kind: 'table',
      name: 'Runway schedule',
      mime: 'application/json',
      sha256: '1633902c6cbba5e7770dbed172df754a25078bb76efe1f23474edc87f1a47655',
      byte_length: 11,
      content: { kind: 'inline', data: { rows: [] } },
      source_ids: [],
      evidence_ids: [],
      derivation_ids: [],
    }
    const answer = answerWithBlocks('See the schedule.', [
      {
        type: 'artifact_ref',
        block_id: 'artifact-block',
        artifact_id: artifact.artifact_id,
      },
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
        streamComplete: false,
        toolPermissions: [pending],
      })
    )

    expect(screen.getByTestId('tool-permission-call-1')).toBeInTheDocument()
  })

  it('hides resolved permission echoes that carry no request arguments', () => {
    renderRow(
      buildMessage({
        toolPermissions: [
          toolPermission({
            arguments: {},
            decision: 'allow',
            status: 'allowed',
          }),
        ],
      })
    )

    expect(screen.queryByTestId('tool-permission-call-1')).not.toBeInTheDocument()
  })

  it('renders a terminal error without accepting untyped answer text as a narrative', () => {
    renderRow(
      buildMessage({
        answerItemId: undefined,
        content: 'Error: Provider failed.',
        document: null,
        attribution: null,
      })
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Error: Provider failed.')
    expect(screen.queryByTestId('attributed-answer-renderer')).not.toBeInTheDocument()
  })

  it('keeps an existing canonical answer visible beside a later terminal error', () => {
    renderRow(
      buildMessage({
        runTimeline: [
          {
            kind: 'error',
            itemId: 'error:run-1',
            message: 'Provider connection closed after publication.',
          },
        ],
      })
    )

    expect(screen.getByTestId('attributed-answer-renderer')).toHaveTextContent('Structured answer')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Provider connection closed after publication.'
    )
  })

  it.each([
    ['like response', 'up'],
    ['dislike response', 'down'],
  ] as const)('delegates persisted %s feedback and regeneration controls', (label, vote) => {
    const onFeedback = vi.fn()
    const onRegenerate = vi.fn()
    renderRow(buildMessage(), { onFeedback, onRegenerate })

    fireEvent.click(screen.getByRole('button', { name: label }))
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate response' }))

    if (vote === 'down') {
      expect(onFeedback).toHaveBeenCalledWith(42, vote, expect.any(Promise))
    } else {
      expect(onFeedback).toHaveBeenCalledWith(42, vote)
    }
    expect(onRegenerate).toHaveBeenCalledWith(42)
  })

  it('completes negative feedback only when the whole effect ends', async () => {
    const onFeedback = vi.fn()
    const { container } = renderRow(buildMessage(), { onFeedback })
    fireEvent.click(screen.getByRole('button', { name: 'dislike response' }))
    const completion = onFeedback.mock.calls[0][2] as Promise<boolean>
    const finished = vi.fn()
    void completion.then(finished)
    // jsdom exposes WebKit animation styles, so React subscribes to this event name.
    fireEvent(container.querySelector('.vestry-feedback-gloom-line')!, new Event('webkitAnimationEnd', { bubbles: true }))
    await Promise.resolve()
    expect(finished).not.toHaveBeenCalled()
    fireEvent(container.querySelector('.vestry-feedback-gloom')!, new Event('webkitAnimationEnd', { bubbles: true }))
    await expect(completion).resolves.toBe(true)
  })

  it.each(['unmount', 'like'] as const)('cancels the pending dialog on %s', async (action) => {
    const onFeedback = vi.fn()
    const { unmount } = renderRow(buildMessage(), { onFeedback })
    fireEvent.click(screen.getByRole('button', { name: 'dislike response' }))
    const completion = onFeedback.mock.calls[0][2] as Promise<boolean>
    if (action === 'unmount') unmount()
    else fireEvent.click(screen.getByRole('button', { name: 'like response' }))
    await expect(completion).resolves.toBe(false)
  })

  it('does not wait for an animation when reduced motion is enabled', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true }))
    try {
      const onFeedback = vi.fn()
      renderRow(buildMessage(), { onFeedback })
      fireEvent.click(screen.getByRole('button', { name: 'dislike response' }))
      expect(onFeedback).toHaveBeenCalledWith(42, 'down')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('omits the empty message actions menu', () => {
    renderRow(buildMessage())

    expect(screen.queryByRole('button', { name: 'More options' })).not.toBeInTheDocument()
    expect(screen.queryByText('No extra actions for this message.')).not.toBeInTheDocument()
  })
})

it('copies the server money presentation from historical evidence without changing its proof text', async () => {
  const answer = parseAttributedAnswer(moneyFixture.monthly)
  renderRow(buildMessage({ ...answer, content: answer.document.plain_text }))
  fireEvent.click(screen.getByRole('button', { name: 'Copy response' }))
  await waitFor(() => expect(copyTextMock).toHaveBeenCalledWith('Expenses: 31,701.46 HKD/月.'))
  expect(answer.document.plain_text).toBe('Expenses: HKD 31,701.46/月.')
})


it('keeps the same evidence row mounted while counts advance and flags settle', () => {
  const message = buildMessage({ isLoading: true, streamComplete: false, content: '' })
  const onDecision = vi.fn()
  const view = (checked: number, completed = false) => (
    <StructuredStrategistRow
      msg={{ ...message, runTimeline: [{
        kind: 'work_activity', itemId: 'checking-run', activityKey: 'checking_evidence',
        status: completed ? 'completed' : 'started',
        metadata: {
          checked_mention_count: checked, total_mention_count: 40,
          ...(completed ? { verification_status: 'flagged' } : {}),
        },
      }] }}
      onToolPermissionDecision={onDecision}
      showLogo={false}
    />
  )
  const { container, rerender } = render(view(3))
  const row = container.querySelector('[data-run-timeline-item="work_activity"]')
  expect(row).toHaveTextContent('Checking evidence 3/40')
  expect(row?.closest('[data-testid="thinking-block"]')).toBeTruthy()
  rerender(view(5))
  expect(row).toHaveTextContent('Checking evidence 5/40')
  rerender(view(40, true))
  expect(row).toHaveTextContent('Evidence checked 40/40 · Issues flagged')
  expect(container.querySelectorAll('[data-run-timeline-item="work_activity"]')).toHaveLength(1)
  expect(container.querySelector('[data-run-timeline-item="work_activity"]')).toBe(row)
})


it('keeps the turn working until a recorded activity starts', () => {
  const message = buildMessage({
    isLoading: true, streamComplete: false, content: '',
    document: null, attribution: null,
  })
  const { container, rerender, onToolPermissionDecision } = renderRow(message)
  expect(screen.queryByText('Preparing answer')).not.toBeInTheDocument()
  for (const count of [1, 2]) {
    rerender(<StructuredStrategistRow msg={{ ...message, providerRetryCount: count }}
      onToolPermissionDecision={onToolPermissionDecision} showLogo={false} />)
    expect(screen.queryByText('Reconnecting…') !== null).toBe(count > 1)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  }
  rerender(<StructuredStrategistRow msg={{ ...message, runTimeline: [{
    kind: 'work_activity', itemId: 'run-1:checking-evidence',
    activityKey: 'checking_evidence', status: 'started',
    metadata: { checked_mention_count: 3, total_mention_count: 40 },
  }] }} onToolPermissionDecision={onToolPermissionDecision} showLogo={false} />)
  expect(container.querySelector('[data-run-timeline-item="work_activity"]')).toHaveTextContent('Checking evidence 3/40')
  expect(screen.queryByText('Preparing answer')).not.toBeInTheDocument()
  rerender(<StructuredStrategistRow msg={{ ...message, answerItemId: undefined }}
    onToolPermissionDecision={onToolPermissionDecision} showLogo={false} />)
  expect(container.querySelector('[data-run-timeline-item="work_activity"]')).toBeNull()
})
