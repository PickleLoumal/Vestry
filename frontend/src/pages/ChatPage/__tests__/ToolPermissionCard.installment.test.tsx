import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from './ProposalCardHarness'
import {
  buildInstallmentProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

describe('ToolPermissionCard.installment', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('renders installment proposals with display names and without source transaction fields', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('花呗')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(screen.queryByText('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')).not.toBeInTheDocument()
    expect(screen.queryByText('bbbbbbbb-cccc-dddd-eeee-ffffffffffff')).not.toBeInTheDocument()
    expect(screen.queryByText('Source Transaction')).not.toBeInTheDocument()
    expect(screen.queryByText('Original Amount')).not.toBeInTheDocument()
    expect(screen.queryByText('Manual Posting')).not.toBeInTheDocument()
    expect(screen.queryByText('Automatic Posting')).not.toBeInTheDocument()
    expect(screen.queryByText('Auto Post')).not.toBeInTheDocument()
    expect(screen.queryByText('Exclude from Budget')).not.toBeInTheDocument()
    expect(screen.queryByText('Exclude from EI')).not.toBeInTheDocument()
  })

  it('renders as a standalone schedule card without proposal actions attached', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.queryByText('Proposal')).not.toBeInTheDocument()
    expect(screen.queryByText('Pending review')).not.toBeInTheDocument()
    expect(screen.queryByText('Memo')).not.toBeInTheDocument()
    expect(
      screen.queryByText('Review and approve the instalment schedule below.')
    ).not.toBeInTheDocument()
    expect(
      within(screen.getByTestId('proposal-transcript')).queryByRole('button', { name: 'Reject' })
    ).not.toBeInTheDocument()
    expect(
      within(screen.getByTestId('proposal-transcript')).queryByRole('button', { name: 'Approve' })
    ).not.toBeInTheDocument()
  })

  it('renders installment approval through the shared composer decision bar', async () => {
    const onApprove = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={onApprove}
        onRejectProposalGroup={vi.fn()}
      />
    )

    expect(screen.getByText('Vestry would like to create 1 installment plan.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(onApprove).toHaveBeenCalledWith(42, 'grp_installment', 1))
    expect(screen.queryByText('Approved')).not.toBeInTheDocument()
    expect(onApprove).toHaveBeenCalledWith(42, 'grp_installment', 1)
  })

  it('promotes the total amount below the installment title', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('Amount')).toBeInTheDocument()
    expect(screen.getByLabelText('3,068.06 CNY')).toBeInTheDocument()
    expect(screen.queryByText('Total amount')).not.toBeInTheDocument()
  })

  it('renders frequency, installments, and fee currency as separate meta rows', () => {
    const group = buildInstallmentProposalGroup()
    group.items[0].current_revision.payload.fee_per_period = 8.3

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const frequencyRow = screen.getByText('Frequency').closest('div')
    const installmentsRow = screen.getByText('Installments').closest('div')
    const feeTotalRow = screen.getByText('Fee Total').closest('div')
    const feePerPeriodRow = screen.getByText('Fee Per Period').closest('div')

    expect(frequencyRow).toHaveTextContent('monthly')
    expect(installmentsRow).toHaveTextContent('12')
    expect(feeTotalRow).toHaveTextContent(/248\.15\s*CNY/)
    expect(feePerPeriodRow).toHaveTextContent(/8\.30\s*CNY/)
    expect(within(feeTotalRow as HTMLElement).getByLabelText('248.15 CNY')).toBeInTheDocument()
    expect(within(feePerPeriodRow as HTMLElement).getByLabelText('8.30 CNY')).toBeInTheDocument()
  })

  it('places the account card below the installment schedule subtitle in read mode', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const accountCard = screen.getByText('花呗')
    const scheduleTitle = screen.getByText('Installment schedule')
    const firstPeriod = screen.getByText('Period #1')

    expect(
      scheduleTitle.compareDocumentPosition(accountCard) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(
      accountCard.compareDocumentPosition(firstPeriod) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
  })

  it('renders ledger card network and last4 in the installment account card', () => {
    const group = buildInstallmentProposalGroup()
    group.items[0].current_revision.details.account_display = 'Pluse HKD'
    group.items[0].current_revision.payload.account_id = 'acct_unionpay'

    const { container } = render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('Pluse HKD')).toBeInTheDocument()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
    expect(container.querySelector('[data-card-network="unionpay"]')).not.toBeNull()
    expect(screen.queryByText(/[*]{4}/)).not.toBeInTheDocument()
  })

  it('renders enabled policy metadata as muted tags', () => {
    const group = buildInstallmentProposalGroup()
    group.items[0].current_revision.payload.auto_post = true
    group.items[0].current_revision.payload.exclude_from_budget = true
    group.items[0].current_revision.payload.exclude_from_ei = false

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const autoPostTag = screen.getByText('Auto Post')
    const budgetTag = screen.getByText('Exclude from Budget')

    expect(autoPostTag).toBeInTheDocument()
    expect(autoPostTag).toHaveClass('text-muted-foreground')
    expect(autoPostTag).not.toHaveClass('text-white')
    expect(budgetTag).toBeInTheDocument()
    expect(budgetTag).toHaveClass('text-muted-foreground')
    expect(screen.queryByText('Exclude from EI')).not.toBeInTheDocument()
    expect(screen.queryByText('Manual Posting')).not.toBeInTheDocument()
    expect(screen.queryByText('Automatic Posting')).not.toBeInTheDocument()
  })

  it('falls back to ledger labels when installment revision details lose display names', () => {
    const group = buildInstallmentProposalGroup()
    const details = group.items[0].current_revision.details
    details.account_display = undefined
    details.category_display = undefined

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('花呗')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.queryByText('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')).not.toBeInTheDocument()
    expect(screen.queryByText('bbbbbbbb-cccc-dddd-eeee-ffffffffffff')).not.toBeInTheDocument()
  })

  it('renders installment account, category, and tags as dropdown controls', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit installment' }))

    expect(screen.getAllByRole('combobox').length).toBeGreaterThanOrEqual(4)
    expect(screen.getByText('花呗 (CNY)')).toBeInTheDocument()
    expect(screen.getByText('购物 / 学习')).toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(
      screen.queryByDisplayValue('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    ).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('购物 / 学习')).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('固定支出')).not.toBeInTheDocument()
  })
})
