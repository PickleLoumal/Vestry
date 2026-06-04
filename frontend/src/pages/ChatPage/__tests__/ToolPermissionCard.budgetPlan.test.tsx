import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
import { budgetAllocationColorByKey } from '../ToolPermissionCard/budgetPlan/BudgetAllocationSankey'
import {
  PROPOSAL_FACTS,
  buildBudgetPlanProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

describe('ToolPermissionCard.budgetPlan', () => {
  beforeEach(setupToolPermissionCardMocks)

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
        facts={PROPOSAL_FACTS}
      />
    )

    expect(screen.getByRole('tab', { name: 'Raise global budget' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.queryByText('Version 4')).not.toBeInTheDocument()
    expect(screen.getByText('50,000 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/\[ref:q_038\]/)).not.toBeInTheDocument()
    expect(screen.getByText('Reallocate inside current cap')).toBeInTheDocument()
    expect(screen.getAllByText('餐饮').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('购物').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('住房').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('3 mo avg').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('9,200').length).toBeGreaterThanOrEqual(1)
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
    const approveRaise = screen.getByRole('button', { name: 'Approve Raise global budget' })
    expect(approveRaise).toBeDisabled()

    fireEvent.click(screen.getByRole('radio', { name: 'Only this month' }))
    expect(approveRaise).toBeEnabled()
    fireEvent.click(approveRaise)

    expect(onApproveProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_budget',
      'itm_raise',
      4,
      { scope: 'this_month' },
      true
    )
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
        facts={PROPOSAL_FACTS}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Reject Raise global budget' }))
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
        facts={PROPOSAL_FACTS}
      />
    )

    const foodStripSegment = container.querySelector('span[title="餐饮"]')
    const foodRow = screen.getAllByText('餐饮')[0]?.closest('tr')

    if (!foodStripSegment || !foodRow) {
      throw new Error('Expected the food strip segment and allocation row to render')
    }

    fireEvent.mouseEnter(foodStripSegment)
    expect(foodRow).toHaveClass('bg-zinc-50')
    expect(screen.getByText('25%')).toBeInTheDocument()

    fireEvent.mouseLeave(foodStripSegment)
    expect(foodRow).not.toHaveClass('bg-zinc-50')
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
        })),
        'earth'
      ).values(),
    ]

    expect(new Set(colors).size).toBe(colors.length)
  })

  it('keeps rejected budget plan cards full opacity with their footer controls visible', () => {
    const proposalGroup = buildBudgetPlanProposalGroup()
    proposalGroup.items[0].status = 'rejected'
    proposalGroup.items[0].current_revision.status = 'rejected'

    render(
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onApproveProposalGroupItem={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onRejectProposalGroupItem={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
        facts={PROPOSAL_FACTS}
      />
    )

    const scopeRadio = screen.getByRole('radio', { name: 'Only this month' })
    const rejectButton = screen.getByRole('button', { name: 'Reject Raise global budget' })
    const approveButton = screen.getByRole('button', { name: 'Approve Raise global budget' })

    expect(scopeRadio).toBeInTheDocument()
    expect(rejectButton).toBeInTheDocument()
    expect(approveButton).toBeInTheDocument()
    expect(scopeRadio).toBeDisabled()
    expect(rejectButton).toBeDisabled()
    expect(approveButton).toBeDisabled()
    expect(rejectButton.closest('.rounded-2xl')?.className).not.toContain('opacity-70')
  })
})
