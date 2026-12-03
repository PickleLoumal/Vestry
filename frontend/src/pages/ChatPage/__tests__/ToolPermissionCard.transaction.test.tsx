import { registerLedgerEditor } from '@/components/ledger-spreadsheet/pendingEdits'
import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { useProposalGroupController } from '@/components/tool-permission/ToolPermissionCard/controller'
import { ToolPermissionCard } from './ProposalCardHarness'
import {
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildMultiCurrencyProposalGroup,
  buildProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

describe('ToolPermissionCard.transaction', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('approves 100 mixed transactions with untagged income and transfers', async () => {
    const group = buildProposalGroup(['Daily Expenses'])
    const template = group.items[0]
    group.items = Array.from({ length: 100 }, (_, index) => ({
      ...template,
      item_id: `item-${index}`,
      display_order: index,
      current_revision: {
        ...template.current_revision,
        payload: {
          ...template.current_revision.payload,
          type: index < 81 ? 'expense' : index < 92 ? 'income' : 'transfer',
          tags: index < 81 ? ['Daily Expenses'] : [],
        },
      },
    }))
    const approve = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={approve}
        onRejectProposalGroup={vi.fn()}
      />
    )
    expect(screen.queryByText(/ledger proposals ready to review/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve all' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Approve all' }))
    await waitFor(() => expect(approve).toHaveBeenCalledWith(42, group.group_id, group.version))
  })

  it('updates required budget tags when the draft switches transaction type', () => {
    const group = buildProposalGroup([])
    group.items[0].current_revision.payload.type = 'income'
    const { result } = renderHook(() =>
      useProposalGroupController({
        proposalGroup: group,
        messageId: 42,
        canAct: true,
        onEditProposalGroupItem: vi.fn(),
      })
    )
    act(() => result.current.startEdit(group.items[0]))
    expect(result.current.editingItemMissingRequiredTag).toBe(false)
    act(() => result.current.setDraftValues((draft) => ({ ...draft, type: 'expense' })))
    expect(result.current.editingItemMissingRequiredTag).toBe(true)
    act(() => result.current.setDraftValues((draft) => ({ ...draft, type: 'transfer' })))
    expect(result.current.editingItemMissingRequiredTag).toBe(false)
  })

  it('keeps the workbook save error as one notification and blocks approval', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    const unregister = registerLedgerEditor('grp_1', async () => {
      toast.error('Could not save the table.', { id: 'proposal-save:grp_1' })
      throw new Error('Could not save the table.')
    })
    const approve = vi.fn()
    try {
      render(
        <ToolPermissionCard
          proposalGroup={buildProposalGroup(['Fixed Expenses'])}
          messageId={42}
          canAct
          onApproveProposalGroup={approve}
          onRejectProposalGroup={vi.fn()}
        />
      )
      fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
      await waitFor(() => expect(errorToast).toHaveBeenCalledTimes(1))
      await waitFor(() => expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled())
      expect(errorToast).toHaveBeenCalledTimes(1)
      expect(approve).not.toHaveBeenCalled()
    } finally {
      unregister()
      toast.dismiss()
      errorToast.mockRestore()
    }
  })

  it('requires a budget tag before approving an expense', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByText('Select a tag for each proposal before approving.')).toBeInTheDocument()
    expect(screen.getByText('Not tagged')).toBeInTheDocument()
    expect(screen.queryByText('Memo', { exact: true })).not.toBeInTheDocument()
    expect(screen.queryByText('Review and approve')).not.toBeInTheDocument()
  })

  it('keeps approval enabled when all pending transaction proposals already have tags', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['Fixed Expenses'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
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
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['Fixed Expenses'])}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Edit line item' })).not.toBeInTheDocument()
  })

  it.each(['approved', 'rejected'] as const)(
    'shows %s only after the server updates the group',
    async (outcome) => {
      const onApprove = vi.fn()
      const onReject = vi.fn()
      const group = buildProposalGroup(['Fixed Expenses'])
      const props = {
        proposalGroup: group,
        messageId: 42,
        canAct: true,
        onApproveProposalGroup: onApprove,
        onRejectProposalGroup: onReject,
      }
      const { rerender } = render(<ToolPermissionCard {...props} />)
      fireEvent.click(
        screen.getByRole('button', { name: outcome === 'approved' ? 'Approve' : 'Reject' })
      )
      await waitFor(() =>
        expect(outcome === 'approved' ? onApprove : onReject).toHaveBeenCalledWith(42, 'grp_1', 3)
      )
      expect(
        screen.queryByText(outcome === 'approved' ? 'Approved' : 'Rejected')
      ).not.toBeInTheDocument()
      rerender(
        <ToolPermissionCard
          {...props}
          proposalGroup={{
            ...group,
            status: outcome,
            items: group.items.map((item) => ({ ...item, status: outcome })),
          }}
        />
      )
      expect(
        await within(screen.getByTestId('proposal-composer-actions')).findByRole('status', {
          name: outcome === 'approved' ? 'Approved' : 'Rejected',
        })
      ).toBeInTheDocument()
      const transcript = within(screen.getByTestId('proposal-transcript'))
      const badge = transcript.getByRole('status', {
        name: outcome === 'approved' ? 'Approved' : 'Rejected',
      })
      const titleRow = transcript.getByText('Proposal', { exact: true }).parentElement
        ?.parentElement
      expect(titleRow).toContainElement(badge)
      expect(badge).toHaveClass('rounded-full', 'ml-auto')
      expect(transcript.getAllByRole('status')).toHaveLength(1)
    }
  )

  it('renders the account card thumbnail without masked digits in transaction proposals', () => {
    const proposalGroup = buildProposalGroup(['Fixed Expenses'])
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

    expect(container.querySelector('[data-card-thumbnail]')).not.toBeNull()
    expect(screen.queryByText('•••• 3197')).not.toBeInTheDocument()
  })

  it('places transaction account mentions below the amount instead of the description', () => {
    const proposalGroup = buildProposalGroup(['Fixed Expenses'])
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

    const accountMention = screen.getByText('汇丰One')
    const amountCell = accountMention.closest('td')
    const row = amountCell?.closest('tr')
    const descriptionCell = row?.querySelector('td:first-child')

    expect(amountCell).toHaveTextContent(/-450\s*CNY/)
    expect(amountCell).toContainElement(accountMention)
    expect(descriptionCell).not.toHaveTextContent('汇丰One')
  })

  it('shows the ledger FX settlement under a foreign-currency expense', () => {
    const proposalGroup = buildProposalGroup(['Fixed Expenses'])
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

  it.each(['pending', 'approved', 'rejected'] as const)(
    'renders %s transaction details identically with or without a historical memo',
    (status) => {
      const group = buildProposalGroup(['Fixed Expenses'])
      group.status = status
      group.items.forEach((item) => {
        item.status = status
        item.current_revision.status = status
      })
      const props = {
        proposalGroup: group,
        messageId: 42,
        canAct: true,
        onApproveProposalGroup: vi.fn(),
        onRejectProposalGroup: vi.fn(),
        onEditProposalGroupItem: vi.fn(),
      }
      const { rerender } = render(<ToolPermissionCard {...props} />)
      expect(screen.queryByText('Memo', { exact: true })).not.toBeInTheDocument()
      expect(screen.queryByText('Review and approve')).not.toBeInTheDocument()
      expect(screen.queryByText('Version 3')).not.toBeInTheDocument()
      expect(screen.getByText('Subtotal:')).toBeInTheDocument()
      const historicalCard = screen.getByTestId('proposal-transcript').innerHTML

      rerender(<ToolPermissionCard {...props} proposalGroup={{ ...group, summary: '' }} />)

      expect(screen.getByTestId('proposal-transcript').innerHTML).toBe(historicalCard)
    }
  )

  it('shows subtotal even when the proposal has only one transaction', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildProposalGroup(['Fixed Expenses'])}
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
        proposalGroup={buildProposalGroup(['Fixed Expenses'])}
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
