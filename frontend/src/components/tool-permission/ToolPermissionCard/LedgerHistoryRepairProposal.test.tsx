import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import type { ProposalItemView } from '../proposals/types'
import { LedgerHistoryRepairProposal } from './LedgerHistoryRepairProposal'

it('shows negative reconstructed openings, preserved balances and reviewable compensation effects', () => {
  const item: ProposalItemView = {
    item_id: 'repair',
    display_order: 0,
    action_type: 'repair_ledger_history',
    status: 'pending',
    execution_result: null,
    current_revision: {
      revision_id: 'r1',
      summary: 'Review history',
      status: 'pending',
      payload: {},
      details: {
        accounts: [
          {
            account_id: 'cash',
            name: 'Bank',
            currency: 'HKD',
            date_before: '2026-02-01',
            opening_before: '100',
            date_after: '2024-04-30',
            opening_after: '-50.00',
            confirmed_current_balance: '500.00',
          },
        ],
        compensations: [
          {
            transaction_id: 't1',
            date: '2026-10-12',
            description: 'Import compensation',
            postings: [{ account_id: 'cash', currency: 'HKD', amount_signed: '-200.00' }],
          },
        ],
      },
      impact_snapshot: {
        monthly_before: [{ as_of: '2024-05-31', net_worth: null }],
        monthly_after: [{ as_of: '2024-05-31', net_worth: 250, reporting_currency: 'HKD' }],
      },
    },
  }
  render(<LedgerHistoryRepairProposal item={item} />)
  expect(screen.getByText('2024-04-30 · -50.00')).toBeInTheDocument()
  expect(screen.getByText('500.00')).toBeInTheDocument()
  expect(screen.getByText(/Bank: -200.00 HKD/)).toBeInTheDocument()
  expect(screen.getByText('未知')).toBeInTheDocument()
  expect(screen.getByText('250 HKD')).toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})
