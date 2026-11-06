import { fireEvent, render, screen } from '@testing-library/react'
import { useEffect, useRef } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from './ProposalCardHarness'
import { budgetAllocationColorByKey } from '../ToolPermissionCard/budgetPlan/BudgetAllocationSankey'
import { useProposalGroupController } from '../ToolPermissionCard/controller'
import type { ProposalGroupView } from '../proposals/types'
import {
  buildBudgetPlanProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

function BudgetPlanHandlerProbe({
  proposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroupItem,
}: {
  proposalGroup: ProposalGroupView
  onApproveProposalGroupItem: ReturnType<typeof vi.fn>
  onRejectProposalGroupItem: ReturnType<typeof vi.fn>
}) {
  const invoked = useRef(false)
  const controller = useProposalGroupController({
    proposalGroup,
    messageId: 42,
    canAct: true,
    onApproveProposalGroupItem,
    onRejectProposalGroupItem,
  })

  useEffect(() => {
    if (invoked.current) {
      return
    }
    invoked.current = true
    void controller.handleBudgetPlanApprove(proposalGroup.items[0], 'this_month')
    void controller.handleBudgetPlanReject(proposalGroup.items[0])
  }, [controller, proposalGroup])

  return null
}

describe('ToolPermissionCard.budgetPlan', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('shows a valid three-decimal currency allocation change', () => {
    const proposalGroup = buildBudgetPlanProposalGroup()
    proposalGroup.items = proposalGroup.items.slice(0, 1)
    const revision = proposalGroup.items[0].current_revision
    Object.assign(revision.payload, {
      currency: 'KWD',
      total_amount: 2,
      allocations: [{ category_id: 'cat_food', amount: 1.001 }],
      tag_allocations: [],
    })
    Object.assign(revision.details, {
      currency: 'KWD',
      previous_total_amount: 2,
      previous_category_allocations: [{ category_id: 'cat_food', amount: 0.999 }],
      previous_tag_allocations: [],
    })
    render(<ToolPermissionCard proposalGroup={proposalGroup} messageId={42} canAct />)
    expect(screen.getAllByLabelText('+0.002 KWD').length).toBeGreaterThan(0)
  })

  it.each(['this_month', 'from_month'] as const)(
    'preserves the proposed %s period in the approval dialog',
    (scope) => {
      const proposalGroup = buildBudgetPlanProposalGroup()
      proposalGroup.items[0].current_revision.payload.scope = scope
      const approve = vi.fn()
      render(
        <ToolPermissionCard
          proposalGroup={proposalGroup}
          messageId={42}
          canAct
          onApproveProposalGroupItem={approve}
        />
      )
      fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
      expect(
        screen.getByRole('radio', {
          name: scope === 'this_month' ? 'Only this month' : 'From this month onward',
        })
      ).toBeChecked()
      fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
      expect(approve).toHaveBeenCalledWith(42, 'grp_budget', 'itm_raise', 4, { scope }, true)
    }
  )

  it('requires a budget plan scope before approving one scenario', () => {
    const onApproveProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={onApproveProposalGroupItem}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('tab', { name: 'Raise global budget' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.queryByText('Version 4')).not.toBeInTheDocument()
    expect(screen.getByText(/月均收入 50,000 HKD/)).toBeInTheDocument()
    expect(screen.getByText('Reallocate inside current cap')).toBeInTheDocument()
    expect(screen.getAllByText('餐饮').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('购物').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('住房').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Before').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('8,500').length).toBeGreaterThanOrEqual(1)
    expect(screen.queryByText('Variable · 23%')).not.toBeInTheDocument()
    expect(screen.getAllByText('+1,500').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('-200').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Buffer').length).toBeGreaterThanOrEqual(2)
    expect(screen.queryByText('cat_food')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_rent')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_shopping')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Reallocate inside current cap' }))
    expect(screen.getByRole('tab', { name: 'Reallocate inside current cap' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.getAllByText('40,000').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('+1,000').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('-500').length).toBeGreaterThanOrEqual(1)

    fireEvent.click(screen.getByRole('tab', { name: 'Raise global budget' }))
    const approveRaise = screen.getByRole('button', { name: 'Approve' })
    expect(approveRaise).toBeEnabled()
    expect(screen.queryByRole('radio', { name: 'Only this month' })).not.toBeInTheDocument()

    fireEvent.click(approveRaise)
    expect(screen.getByRole('dialog', { name: 'Apply budget plan' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Only this month' }))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))

    expect(onApproveProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_budget',
      'itm_raise',
      4,
      { scope: 'this_month' },
      true
    )
  })

  it('moves allocation statistics into the info hover card beside the allocation name', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onRejectProposalGroupItem={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const foodInfoButton = screen.getAllByRole('button', { name: 'Allocation stats for 餐饮' })[0]
    fireEvent.pointerEnter(foodInfoButton)

    expect(screen.getByText('Sample')).toBeInTheDocument()
    expect(screen.getByText('Center')).toBeInTheDocument()
    expect(screen.getByText('Spread')).toBeInTheDocument()
    expect(screen.getByText('Percentiles')).toBeInTheDocument()
    expect(screen.getByText('Budget read')).toBeInTheDocument()
    expect(screen.getByText('SD')).toBeInTheDocument()
    expect(screen.getByText('CV')).toBeInTheDocument()
    expect(screen.getByText('Variable · 23%')).toBeInTheDocument()
    expect(screen.getByText('P75 target')).toBeInTheDocument()
    expect(screen.getByText('P90 reserve')).toBeInTheDocument()
    expect(screen.getByText('P95 tail')).toBeInTheDocument()
    expect(screen.getByText('Reserve hint')).toBeInTheDocument()
    expect(screen.getByText('Buffer need')).toBeInTheDocument()
  })

  it('rejects one budget plan scenario without rejecting the group', () => {
    const onRejectProposalGroup = vi.fn()
    const onRejectProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={vi.fn()}
        onRejectProposalGroup={onRejectProposalGroup}
        onRejectProposalGroupItem={onRejectProposalGroupItem}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(onRejectProposalGroupItem).toHaveBeenCalledWith(42, 'grp_budget', 'itm_raise', 4)
    expect(onRejectProposalGroup).not.toHaveBeenCalled()
  })

  it('highlights the matching allocation row when hovering a composition strip segment', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onRejectProposalGroupItem={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const foodStripSegment = container.querySelector('span[title="餐饮"]')
    const foodRow = screen.getAllByText('餐饮')[0]?.closest('tr')

    if (!foodStripSegment || !foodRow) {
      throw new Error('Expected the food strip segment and allocation row to render')
    }

    fireEvent.mouseEnter(foodStripSegment)
    expect(foodRow).toHaveClass('bg-surface-soft')
    expect(screen.getByText('25%')).toBeInTheDocument()

    fireEvent.mouseLeave(foodStripSegment)
    expect(foodRow).not.toHaveClass('bg-surface-soft')
  })

  it('does not reuse colors across the current budget category allocation set', () => {
    const colors = [
      ...budgetAllocationColorByKey(
        [
          { key: 'cat_app', label: 'App 订阅', amount: 1800 },
          { key: 'cat_transport', label: '交通', amount: 1800 },
          { key: 'cat_rent', label: '住房', amount: 18000 },
          { key: 'cat_travel', label: '旅行', amount: 2500 },
          { key: 'cat_gift', label: '礼物', amount: 1000 },
          { key: 'cat_social', label: '社交', amount: 1200 },
          { key: 'cat_food', label: '餐饮', amount: 10000 },
          { key: 'cat_shopping', label: '购物', amount: 2500 },
        ].map((row) => ({
          ...row,
          previousAmount: null,
          delta: null,
          threeMonthAverage: null,
          allocationStats: null,
        })),
        'earth'
      ).values(),
    ]

    expect(new Set(colors).size).toBe(colors.length)
  })

  it('removes resolved scenario decisions and keeps remaining scenarios actionable', () => {
    const proposalGroup = buildBudgetPlanProposalGroup()
    proposalGroup.items[0].status = 'rejected'
    proposalGroup.items[0].current_revision.status = 'rejected'
    render(
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        messageId={42}
        canAct
        onApproveProposalGroupItem={vi.fn()}
        onRejectProposalGroupItem={vi.fn()}
      />
    )
    expect(screen.getByTestId('proposal-composer-actions')).toBeEmptyDOMElement()
    fireEvent.click(screen.getByRole('tab', { name: 'Reallocate inside current cap' }))
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled()
  })

  it('does not submit stale item-level budget decisions for resolved scenarios', () => {
    const proposalGroup = buildBudgetPlanProposalGroup()
    proposalGroup.items[0].status = 'rejected'
    proposalGroup.items[0].current_revision.status = 'rejected'
    const onApproveProposalGroupItem = vi.fn()
    const onRejectProposalGroupItem = vi.fn()

    render(
      <BudgetPlanHandlerProbe
        proposalGroup={proposalGroup}
        onApproveProposalGroupItem={onApproveProposalGroupItem}
        onRejectProposalGroupItem={onRejectProposalGroupItem}
      />
    )

    expect(onApproveProposalGroupItem).not.toHaveBeenCalled()
    expect(onRejectProposalGroupItem).not.toHaveBeenCalled()
  })
})
