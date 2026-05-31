import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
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
    expect(screen.getAllByText('Pending review')).toHaveLength(1)
    expect(screen.getByText('22,000 HKD')).toBeInTheDocument()
    expect(screen.queryByText(/\[ref:q_038\]/)).not.toBeInTheDocument()
    expect(screen.getByText('Reallocate inside current cap')).toBeInTheDocument()
    expect(screen.getAllByText('餐饮')).toHaveLength(1)
    expect(screen.getAllByText('购物')).toHaveLength(1)
    expect(screen.getAllByText('住房')).toHaveLength(1)
    expect(screen.getByText('+1,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('-900 HKD')).toBeInTheDocument()
    expect(screen.queryByText('cat_food')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_rent')).not.toBeInTheDocument()
    expect(screen.queryByText('cat_shopping')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Reallocate inside current cap' }))
    expect(screen.queryByText('22,000 HKD')).not.toBeInTheDocument()
    expect(screen.getByText('18,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('+400 HKD')).toBeInTheDocument()
    expect(screen.getByText('-300 HKD')).toBeInTheDocument()
    expect(screen.queryByText('+1,000 HKD')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Raise global budget' }))
    const approveRaise = screen.getByRole('button', { name: 'Approve Raise global budget' })
    expect(approveRaise).toBeDisabled()

    fireEvent.change(screen.getByLabelText('Scope for Raise global budget'), {
      target: { value: 'this_month' },
    })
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
})
