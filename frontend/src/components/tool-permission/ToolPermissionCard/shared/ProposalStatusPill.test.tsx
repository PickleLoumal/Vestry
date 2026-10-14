import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { ProposalGroupView } from '../../proposals/types'
import { ProposalGroupCard, ToolPermissionCardLookupDataProvider } from '../controller'
import {
  TOOL_PERMISSION_LOOKUP_DATA,
  buildAccountReconciliationProposalGroup,
  buildBudgetPlanProposalGroup,
  buildGoalDefinitionProposalGroup,
  buildInstallmentProposalGroup,
  buildProposalGroup,
  buildSubscriptionChangeProposalGroup,
} from '../fixtures'
import { ProposalStatusPill, proposalItemStatus } from './ProposalStatusPill'

describe('proposal status presentation', () => {
  it('uses the same approved pill as the attachment reference, with no visible automatic-approval caption', () => {
    const { container } = render(<ProposalStatusPill status="approved" />)
    const status = screen.getByRole('status', { name: 'Approved' })
    expect(status).toHaveAttribute('data-slot', 'vestry-decision-pill')
    expect(status).toHaveClass('text-emerald-ink')
    expect(status.querySelector('.bg-emerald-700')).not.toBeNull()
    expect(container).not.toHaveTextContent('Approved by Approve for me')
  })

  it('keeps pending items pending in mixed groups and never presents failed/rejected items as approved', () => {
    expect(proposalItemStatus('pending', 'partially_approved')).toBe('pending')
    expect(proposalItemStatus('pending', 'approved')).toBe('approved')
    expect(proposalItemStatus('failed', 'approved')).toBe('failed')
    expect(proposalItemStatus('rejected', 'approved')).toBe('rejected')
    const { rerender } = render(<ProposalStatusPill status="pending" />)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    rerender(<ProposalStatusPill status="failed" />)
    expect(screen.getByRole('status', { name: 'Failed' })).toBeInTheDocument()
    expect(screen.queryByText('Approved')).not.toBeInTheDocument()
  })

  const base = buildAccountReconciliationProposalGroup()
  const group = (
    kind: string,
    details: Record<string, unknown>,
    payload: Record<string, unknown> = {}
  ): ProposalGroupView => ({
    ...base,
    kind,
    items: [
      {
        ...base.items[0],
        current_revision: { ...base.items[0].current_revision, details, payload },
      },
    ],
  })
  const examples: [string, () => ProposalGroupView][] = [
    ['transactions', buildProposalGroup],
    ['subscriptions', buildSubscriptionChangeProposalGroup],
    ['installments', buildInstallmentProposalGroup],
    ['goals', buildGoalDefinitionProposalGroup],
    ['reconciliation', buildAccountReconciliationProposalGroup],
    ['budget', buildBudgetPlanProposalGroup],
    [
      'category',
      () =>
        group(
          'category_change',
          { after: { name: 'Food', full_path: 'Food', type: 'expense' } },
          { change: { action: 'create' } }
        ),
    ],
    [
      'payment',
      () => group('credit_card_payment', { payment_currency: 'HKD', payment_amount: '10.00' }),
    ],
    [
      'statement',
      () => group('credit_card_statement_control', { control: 'reminders', enabled: false }),
    ],
    [
      'account',
      () =>
        group(
          'account_change',
          { account_name: 'Daily' },
          { action: 'update', fields: { name: 'Daily' } }
        ),
    ],
    ['history repair', () => group('ledger_history_repair', {})],
    [
      'transaction change',
      () =>
        group(
          'transaction_change',
          { before: {}, after: {} },
          { patch: { description: 'Changed' } }
        ),
    ],
  ]
  const terminalExamples = examples.flatMap(([kind, build]) =>
    (['approved', 'rejected'] as const).map((status) => [kind, status, build] as const)
  )
  it.each(terminalExamples)(
    'shows %s %s inside the card using the shared pill and removes footer captions',
    (_kind, outcome, build) => {
      const proposal = build()
      proposal.status = outcome
      proposal.approval_grant = { mode: 'approve_for_me', grant_id: 'grant', updated_at: null }
      proposal.items = proposal.items.map((item) => ({ ...item, status: outcome }))
      const { container } = render(
        <QueryClientProvider
          client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
        >
          <MemoryRouter>
            <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
              <ProposalGroupCard proposalGroup={proposal} messageId={1} canAct={false} />
            </ToolPermissionCardLookupDataProvider>
          </MemoryRouter>
        </QueryClientProvider>
      )
      const statuses = container.querySelectorAll(
        `[aria-label="${outcome === 'approved' ? 'Approved' : 'Rejected'}"]`
      )
      expect(statuses.length).toBeGreaterThan(0)
      for (const status of statuses) {
        expect(status).toHaveAttribute('data-slot', 'vestry-decision-pill')
        expect(status).toHaveClass('h-8', 'rounded-full')
        expect(
          status.querySelector(outcome === 'approved' ? '.bg-emerald-700' : '.bg-zinc-600')
        ).not.toBeNull()
      }
      expect(screen.queryByText('Approved by Approve for me')).not.toBeInTheDocument()
      expect(container.querySelector('output.mt-2')).toBeNull()
    }
  )
})
