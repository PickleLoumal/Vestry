import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { RunTimelineRenderContext } from '../RunActivityTimeline'
import { StructuredStrategistRow } from '../StructuredStrategistRow'
import type { ChatMessage, ProposalGroupView, RunTimelineItem, ToolPermissionState } from '../types'

type RenderItem = (
  item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
  context: RunTimelineRenderContext
) => ReactNode
const observed = vi.hoisted(() => ({ renderItem: null as RenderItem | null }))

// Observe the actual callback handed to the timeline. Its dependencies and
// proposal/permission resolution remain owned by StructuredStrategistRow.
vi.mock('../ThinkingBlock', () => ({
  ThinkingBlock: ({
    runTimeline = [],
    renderRunItem,
  }: {
    runTimeline?: RunTimelineItem[]
    renderRunItem?: RenderItem
  }) => {
    observed.renderItem = renderRunItem ?? null
    return (
      <>
        {runTimeline.map((item) =>
          item.kind === 'proposal' || item.kind === 'permission' ? (
            <div key={item.kind === 'proposal' ? item.groupId : item.callId}>
              {renderRunItem?.(item, { isActive: false, timelineActive: true })}
            </div>
          ) : null
        )}
      </>
    )
  },
  ToolActivityRow: ({ step }: { step: { action: string; metadata?: Record<string, unknown> } }) => (
    <p
      data-testid="activity"
      data-status={String(step.metadata?.proposal_status ?? step.metadata?.status)}
    >
      {step.action}
    </p>
  ),
  webSearchActivityAction: () => '',
}))
vi.mock('@/components/widgets', () => ({
  AttributedAnswerRenderer: () => null,
  pendingAnswerItemId: (id: number) => `pending:${id}`,
  isPendingAnswerItemId: (id: string) => id.startsWith('pending:'),
}))
vi.mock('../ChatCsvPreview', () => ({ ChatSourceAttachment: () => null }))

const group = (groupId: string, overrides: Partial<ProposalGroupView> = {}): ProposalGroupView => ({
  group_id: groupId,
  kind: 'transaction_batch',
  status: 'pending',
  title: 'Review transaction',
  summary: '',
  version: 1,
  items: [],
  ...overrides,
})
const proposal = (value: ProposalGroupView): RunTimelineItem => ({
  kind: 'proposal',
  groupId: value.group_id,
  proposalGroup: value,
})
const tail = (text: string): RunTimelineItem => ({
  kind: 'thinking',
  itemId: 'tail',
  text,
  completedAtMs: null,
})
const message = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: 1,
  role: 'strategist',
  content: '',
  isLoading: true,
  streamComplete: false,
  thinkingStartTime: 1,
  ...overrides,
})

beforeEach(() => {
  observed.renderItem = null
})

describe('timeline proposal projection sharing', () => {
  it('retains the renderer across unrelated deltas with non-empty ordered groups', () => {
    const first = group('first')
    const second = group('second')
    const history = [proposal(first), proposal(second)]
    const view = render(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [...history, tail('a')],
          proposalGroups: [first, second],
        })}
      />
    )
    const previous = observed.renderItem
    expect(previous).not.toBeNull()
    for (const text of ['ab', 'abc', 'abcd']) {
      view.rerender(
        <StructuredStrategistRow
          msg={message({
            runTimeline: [...history, tail(text)],
            proposalGroups: [first, second],
          })}
        />
      )
      expect(observed.renderItem).toBe(previous)
    }
    expect(screen.getAllByTestId('activity')).toHaveLength(2)
  })

  it('publishes same-version hydrated status changes and never regresses to an older snapshot', () => {
    const pending = group('first')
    const history = [proposal(pending)]
    const view = render(
      <StructuredStrategistRow msg={message({ runTimeline: [...history, tail('a')] })} />
    )
    const before = observed.renderItem
    const approved = group('first', { status: 'approved' })
    view.rerender(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [...history, tail('ab')],
          proposalGroups: [approved],
        })}
      />
    )
    expect(observed.renderItem).not.toBe(before)
    expect(screen.getByTestId('activity')).toHaveAttribute('data-status', 'approved')
    const hydratedCallback = observed.renderItem
    view.rerender(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [...history, tail('abc')],
          proposalGroups: [approved],
        })}
      />
    )
    expect(observed.renderItem).toBe(hydratedCallback)
    expect(screen.getByTestId('activity')).toHaveAttribute('data-status', 'approved')
  })

  it('invalidates on removal, insertion, order changes and new group identities', () => {
    const first = group('first')
    const second = group('second')
    const view = render(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [proposal(first), proposal(second), tail('a')],
        })}
      />
    )
    let previous = observed.renderItem
    for (const groups of [[second, first], [second], [second, first], [second, { ...first }]]) {
      view.rerender(
        <StructuredStrategistRow
          msg={message({
            runTimeline: [...groups.map(proposal), tail('b')],
          })}
        />
      )
      expect(observed.renderItem).not.toBe(previous)
      expect(screen.getAllByTestId('activity')).toHaveLength(groups.length)
      previous = observed.renderItem
    }
  })

  it('still propagates permission resolution and evidence reference changes', () => {
    const pending: ToolPermissionState = {
      callId: 'permission',
      toolName: 'delete_transaction',
      arguments: { transaction_id: 'tx' },
      decision: 'ask',
      status: 'pending',
    }
    const permission: RunTimelineItem = {
      kind: 'permission',
      callId: pending.callId,
      permission: pending,
    }
    const evidence: NonNullable<ChatMessage['liveEvidence']> = []
    const view = render(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [permission, tail('a')],
          toolPermissions: [pending],
          liveEvidence: evidence,
        })}
      />
    )
    const initial = observed.renderItem
    const allowed: ToolPermissionState = { ...pending, decision: 'allow', status: 'allowed' }
    const permissions = [allowed]
    view.rerender(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [permission, tail('ab')],
          toolPermissions: permissions,
          liveEvidence: evidence,
        })}
      />
    )
    expect(observed.renderItem).not.toBe(initial)
    expect(screen.getByTestId('activity')).toHaveAttribute('data-status', 'allowed')
    const resolved = observed.renderItem
    view.rerender(
      <StructuredStrategistRow
        msg={message({
          runTimeline: [permission, tail('abc')],
          toolPermissions: permissions,
          liveEvidence: [],
        })}
      />
    )
    expect(observed.renderItem).not.toBe(resolved)
  })
})
