import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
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
    expect(screen.getByText('Manual Posting')).toBeInTheDocument()
    expect(screen.getByText('Exclude from Budget')).toBeInTheDocument()
    expect(screen.getByText('Exclude from EI')).toBeInTheDocument()
  })

  it('renders as a standalone schedule card without the generic proposal shell', () => {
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
    expect(screen.getByRole('button', { name: 'Reject' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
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
    expect(screen.getByText('3,068.06')).toBeInTheDocument()
    expect(screen.getByText('CNY')).toBeInTheDocument()
    expect(screen.queryByText('Total amount')).not.toBeInTheDocument()
  })

  it('places the account card above the title in read mode', () => {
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
    const title = screen.getByText('索尼相机分期')
    const amountLabel = screen.getByText('Amount')

    expect(
      accountCard.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(
      title.compareDocumentPosition(amountLabel) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
  })

  it('places the posting behavior card below the installment schedule', () => {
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

    const finalPeriod = screen.getByText('Period #12')
    const postingCard = screen.getByText('Manual Posting')

    expect(
      finalPeriod.compareDocumentPosition(postingCard) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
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

  it('keeps footer actions visually stable while policy badge patch is pending', () => {
    const onEditProposalGroupItem = vi.fn(() => new Promise<void>(() => {}))
    const onApproveProposalGroup = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildInstallmentProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={onApproveProposalGroup}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Auto Post' }))

    const approve = screen.getByRole('button', { name: 'Approve' })
    expect(approve).not.toBeDisabled()
    expect(approve).toHaveAttribute('aria-disabled', 'true')

    fireEvent.click(approve)
    expect(onApproveProposalGroup).not.toHaveBeenCalled()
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
