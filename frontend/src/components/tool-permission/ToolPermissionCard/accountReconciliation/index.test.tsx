import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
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
        <MemoryRouter>
          <ProposalGroupCard proposalGroup={proposalGroup} messageId={1} canAct={false} />
        </MemoryRouter>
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

  it('places the terminal state in the card header without a footer status', () => {
    const approved = { ...proposalGroup, status: 'approved' }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ProposalGroupCard proposalGroup={approved} messageId={1} canAct={false} />
        </MemoryRouter>
      </QueryClientProvider>
    )
    const status = screen.getByRole('status', { name: 'Approved' })
    expect(status.closest('header')).toHaveTextContent('Daily account')
    expect(container.querySelector('[data-reconciliation-proposal-stack] ~ output')).toBeNull()
    expect(screen.getAllByText('Approved')).toHaveLength(1)
  })

  it('keeps each item status when a group has mixed decisions, and expands all accounts on hover', () => {
    const first = { ...proposalGroup.items[0], status: 'approved' }
    const second = {
      ...proposalGroup.items[0],
      item_id: 'item-2',
      display_order: 1,
      current_revision: {
        ...proposalGroup.items[0].current_revision,
        details: {
          ...proposalGroup.items[0].current_revision.details,
          account_name: 'Savings account',
        },
      },
    }
    const group = { ...proposalGroup, status: 'partially_approved', items: [first, second] }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ProposalGroupCard proposalGroup={group} messageId={1} canAct={false} />
        </MemoryRouter>
      </QueryClientProvider>
    )
    const stage = container.querySelector('[data-expanded]') as HTMLElement
    expect(screen.getByRole('status', { name: 'Approved' })).toBeInTheDocument()
    expect(screen.queryByRole('status', { name: 'Partially approved' })).not.toBeInTheDocument()
    expect(screen.getAllByRole('region', { name: 'Account reconciliation details' })).toHaveLength(
      1
    )
    fireEvent.pointerEnter(stage)
    expect(screen.getAllByRole('region', { name: 'Account reconciliation details' })).toHaveLength(
      2
    )
    expect(container.querySelector('[inert]')).toBeNull()
    fireEvent.pointerLeave(stage)
    expect(screen.getAllByRole('region', { name: 'Account reconciliation details' })).toHaveLength(
      1
    )
  })

  it('shows the same Approved label for automatic approval without repeating captions below the card', () => {
    const approved: ProposalGroupView = {
      ...proposalGroup,
      status: 'approved',
      approval_grant: { mode: 'approve_for_me', grant_id: 'grant-1', updated_at: null },
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <ProposalGroupCard proposalGroup={approved} messageId={1} canAct={false} />
        </MemoryRouter>
      </QueryClientProvider>
    )
    const status = screen.getByRole('status', { name: 'Approved' })
    expect(status.closest('header')).toHaveTextContent('Daily account')
    expect(screen.queryByText('Approved by Approve for me')).not.toBeInTheDocument()
  })
})
