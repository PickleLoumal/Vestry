import { fireEvent, render, screen } from '@testing-library/react'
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
      <>
        <ToolPermissionCard
          proposalGroup={buildProposalGroup()}
          messageId={42}
          canAct
          hideActions
          onEditProposalGroupItem={vi.fn()}
        />
        <ToolPermissionCard
          proposalGroup={buildProposalGroup()}
          messageId={42}
          canAct
          decisionOnly
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
        />
      </>
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByText('Select a tag for each proposal before approving.')).toBeInTheDocument()
    expect(screen.getByText('Not tagged')).toBeInTheDocument()
  })

  it('keeps approval enabled when all pending transaction proposals already have tags', () => {
    render(
      <>
        <ToolPermissionCard
          proposalGroup={buildProposalGroup(['固定支出'])}
          messageId={42}
          canAct
          hideActions
          onEditProposalGroupItem={vi.fn()}
        />
        <ToolPermissionCard
          proposalGroup={buildProposalGroup(['固定支出'])}
          messageId={42}
          canAct
          decisionOnly
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
        />
      </>
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(
      screen.queryByText('Select a tag for each proposal before approving.')
    ).not.toBeInTheDocument()
    expect(screen.getByText('#Fixed')).toHaveClass('vestry-type-xs')
    expect(screen.queryByText('Not tagged')).not.toBeInTheDocument()
  })

  it('does not show an edit button while a transaction proposal is awaiting approval', () => {
    render(
      <>
        <ToolPermissionCard
          proposalGroup={buildProposalGroup(['固定支出'])}
          messageId={42}
          canAct
          hideActions
          onEditProposalGroupItem={vi.fn()}
        />
        <ToolPermissionCard
          proposalGroup={buildProposalGroup(['固定支出'])}
          messageId={42}
          canAct
          decisionOnly
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
        />
      </>
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Edit line item' })).not.toBeInTheDocument()
  })

  it('morphs transaction decisions into transient approved and rejected pills', async () => {
    const onApprove = vi.fn()
    const onReject = vi.fn()
    const { unmount } = render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        decisionOnly
        onApproveProposalGroup={onApprove}
        onRejectProposalGroup={onReject}
      />
    )

    expect(screen.getByText('Vestry would like to write 1 transaction.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(await screen.findByText('Approved')).toBeInTheDocument()
    expect(onApprove).toHaveBeenCalledWith(42, 'grp_1', 3)

    unmount()
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['固定支出'])}
        messageId={42}
        canAct
        decisionOnly
        onApproveProposalGroup={onApprove}
        onRejectProposalGroup={onReject}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(await screen.findByText('Rejected')).toBeInTheDocument()
    expect(onReject).toHaveBeenCalledWith(42, 'grp_1', 3)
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

  it('places transaction account pills below the amount instead of the description', () => {
    const proposalGroup = buildProposalGroup(['固定支出'])
    proposalGroup.items[0].current_revision.payload.source_account_id = 'acct_unionpay'

    render(
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const accountPill = screen.getByText('•••• 3197')
    const amountCell = accountPill.closest('td')
    const row = amountCell?.closest('tr')
    const descriptionCell = row?.querySelector('td:first-child')

    expect(amountCell).toHaveTextContent(/-450\s*CNY/)
    expect(amountCell).toContainElement(accountPill)
    expect(descriptionCell).not.toHaveTextContent('•••• 3197')
  })

  it('shows the ledger FX settlement under a foreign-currency expense', () => {
    const proposalGroup = buildProposalGroup(['固定支出'])
    proposalGroup.items[0].current_revision.payload.amount = 17.74
    proposalGroup.items[0].current_revision.payload.currency = 'USD'
    proposalGroup.items[0].current_revision.payload.settled_amount = 138.37
    proposalGroup.items[0].current_revision.payload.settled_currency = 'HKD'

    render(
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByLabelText('-17.74 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('-138.37 HKD')).toBeInTheDocument()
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

    expect(container.textContent).toMatch(/\+2,000\s*HKD/)
    expect(container.textContent).toMatch(/-450\s*HKD/)
    expect(screen.getAllByText('Subtotal:')).toHaveLength(2)
    expect(screen.queryByText('Income:')).not.toBeInTheDocument()
    expect(screen.queryByText('Expense:')).not.toBeInTheDocument()
    expect(screen.queryByText('Net:')).not.toBeInTheDocument()

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    const incomeIndex = normalizedText.search(/\+2,000\s*HKD/)
    const incomeSubtotalIndex = normalizedText.search(/Subtotal:\s*2,000\s*HKD/)
    const expenseIndex = normalizedText.search(/-450\s*HKD/)
    const expenseSubtotalIndex = normalizedText.search(/Subtotal:\s*450\s*HKD/)

    expect(incomeIndex).toBeGreaterThan(-1)
    expect(incomeSubtotalIndex).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(expenseIndex).toBeGreaterThan(-1)
    expect(expenseSubtotalIndex).toBeGreaterThan(-1)
    expect(incomeIndex).toBeLessThan(incomeSubtotalIndex)
    expect(incomeSubtotalIndex).toBeLessThan(normalizedText.indexOf('午餐'))
    expect(expenseIndex).toBeLessThan(expenseSubtotalIndex)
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
    const expenseSubtotalIndex = normalizedText.search(/Subtotal:\s*475\s*HKD/)
    const incomeSubtotalIndex = normalizedText.search(/Subtotal:\s*2,000\s*HKD/)

    expect(normalizedText.indexOf('午餐')).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('Coffee')).toBeGreaterThan(-1)
    expect(expenseSubtotalIndex).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('四月工资')).toBeGreaterThan(-1)
    expect(incomeSubtotalIndex).toBeGreaterThan(-1)
    expect(normalizedText.indexOf('午餐')).toBeLessThan(normalizedText.indexOf('Coffee'))
    expect(normalizedText.indexOf('Coffee')).toBeLessThan(expenseSubtotalIndex)
    expect(expenseSubtotalIndex).toBeLessThan(normalizedText.indexOf('四月工资'))
    expect(normalizedText.indexOf('四月工资')).toBeLessThan(incomeSubtotalIndex)
  })
})
