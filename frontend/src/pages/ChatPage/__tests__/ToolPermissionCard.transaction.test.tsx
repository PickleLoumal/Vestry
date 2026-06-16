import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
import {
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildMultiCurrencyProposalGroup,
  buildProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

describe('ToolPermissionCard.transaction', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('disables approval when a pending transaction proposal is missing tags', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByText('Select a tag for each proposal before approving.')).toBeInTheDocument()
    expect(screen.getByText('Not tagged')).toBeInTheDocument()
  })

  it('keeps approval enabled when all pending transaction proposals already have tags', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(
      screen.queryByText('Select a tag for each proposal before approving.')
    ).not.toBeInTheDocument()
    expect(screen.getByText('#Fixed')).toBeInTheDocument()
    expect(screen.queryByText('Not tagged')).not.toBeInTheDocument()
  })

  it('does not show an edit button while a transaction proposal is awaiting approval', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Edit line item' })).not.toBeInTheDocument()
  })

  it('renders the account card network logo in transaction proposal account pills', () => {
    const proposalGroup = buildProposalGroup(['固定支出'])
    proposalGroup.items[0].current_revision.payload.source_account_id = 'acct_unionpay'

    const { container } = render(
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(container.querySelector('[data-card-network="unionpay"]')).not.toBeNull()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
  })

  it('stretches the memo footer content instead of centering it', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const memoFooter = screen.getByText('Review and approve').parentElement?.parentElement
    expect(memoFooter).not.toBeNull()
    expect(memoFooter).toHaveClass('items-stretch')
  })

  it('shows subtotal even when the proposal has only one transaction', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const subtotalLabel = screen.getByText('Subtotal:')
    expect(subtotalLabel).toBeInTheDocument()
    expect(subtotalLabel.parentElement).not.toBeNull()
    expect(subtotalLabel.parentElement).toHaveTextContent(/Subtotal:\s*450(?:\.0+)?\s*CNY/)
  })

  it('shows per-currency subtotals for multi-currency transaction batches', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildMultiCurrencyProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('Subtotal:')).toBeInTheDocument()

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText).toMatch(/Subtotal:\s*450(?:\.0+)?\s*CNY\s*25(?:\.0+)?\s*HKD/)
  })

  it('keeps an invoice footer spacer without decorative thank-you copy', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.queryByText('THANK YOU')).not.toBeInTheDocument()
    expect(screen.queryByText('For choosing Vestry')).not.toBeInTheDocument()
    expect(container.querySelector('[data-invoice-footer-spacer]')).not.toBeNull()
    const spacerCell = container.querySelector('[data-invoice-footer-spacer]')?.closest('td')
    expect(spacerCell).not.toBeNull()
    expect(spacerCell).toHaveAttribute('colspan', '3')
  })

  it('renders separate subtotals for income and expense sections in mixed batches', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildMixedProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByText('+2,000 HKD')).toBeInTheDocument()
    expect(screen.getByText('-450 HKD')).toBeInTheDocument()
    expect(screen.getAllByText('Subtotal:')).toHaveLength(2)
    expect(screen.queryByText('Income:')).not.toBeInTheDocument()
    expect(screen.queryByText('Expense:')).not.toBeInTheDocument()
    expect(screen.queryByText('Net:')).not.toBeInTheDocument()

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText.indexOf('+2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('-450 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 450 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('+2,000 HKD')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 2,000 HKD')
    )
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeLessThan(
      normalizedText.indexOf('午餐')
    )
    expect(normalizedText.indexOf('-450 HKD')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 450 HKD')
    )
    expect(container.querySelectorAll('[data-section-subtotal-gap]')).toHaveLength(1)
  })

  it('keeps income and expense rows in separate contiguous invoice sections when backend order is interleaved', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildInterleavedMixedProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Coffee')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 475 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('四月工资')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Subtotal: 2,000 HKD')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeLessThan(normalizedText.indexOf('Coffee'))
    expect(normalizedText.indexOf('Coffee')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 475 HKD')
    )
    expect(normalizedText.indexOf('Subtotal: 475 HKD')).toBeLessThan(
      normalizedText.indexOf('四月工资')
    )
    expect(normalizedText.indexOf('四月工资')).toBeLessThan(
      normalizedText.indexOf('Subtotal: 2,000 HKD')
    )
  })
})
