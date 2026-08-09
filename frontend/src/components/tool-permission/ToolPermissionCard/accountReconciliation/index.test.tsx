import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ProposalGroupView } from '../../proposals/types'
import { ProposalGroupCard } from '../controller'

const proposalGroup: ProposalGroupView = {
  group_id: 'group-1',
  kind: 'account_reconciliation',
  status: 'pending',
  title: 'Account reconciliation ready',
  summary: '',
  version: 1,
  items: [
    {
      item_id: 'item-1',
      display_order: 0,
      action_type: 'reconcile_account_balance',
      status: 'pending',
      execution_result: null,
      current_revision: {
        revision_id: 'revision-1',
        summary: 'Reconcile Daily account',
        status: 'pending',
        payload: {},
        impact_snapshot: {},
        details: {
          account_name: 'Daily account',
          account_type: 'asset',
          currency: 'KWD',
          balance_before: '90.123',
          target_balance: '100.123',
          difference_amount: '10.000',
          transaction_date: '2026-08-09',
          notes: 'Bank statement balance',
        },
      },
    },
  ],
}

describe('account reconciliation proposal', () => {
  it('renders the frozen balance change instead of the transaction table fallback', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })

    render(
      <QueryClientProvider client={queryClient}>
        <ProposalGroupCard proposalGroup={proposalGroup} messageId={1} canAct={false} hideActions />
      </QueryClientProvider>
    )

    const proposal = screen.getByRole('region', { name: 'Account reconciliation details' })
    expect(proposal).toHaveTextContent('Reconcile')
    expect(proposal).toHaveTextContent('Daily account')
    expect(screen.getByLabelText('100.123 KWD')).toBeInTheDocument()
    expect(screen.getByLabelText('Description')).toHaveValue('Bank statement balance')
    expect(screen.getByLabelText('Description')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Date: Aug 9, 2026')).toBeInTheDocument()
    expect(screen.getByLabelText('Increase adjustment of 10.000 KWD')).toBeInTheDocument()
    expect(screen.queryByText('Current balance')).not.toBeInTheDocument()
  })
})
