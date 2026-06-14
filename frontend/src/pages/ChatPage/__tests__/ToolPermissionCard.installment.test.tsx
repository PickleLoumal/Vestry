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
    expect(screen.getByText('Auto Post')).toBeInTheDocument()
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

  it('falls back to ledger labels when installment revision details lose display names', () => {
    const group = buildInstallmentProposalGroup()
    const details = group.items[0].current_revision.details
    delete details.account_display
    delete details.category_display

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
