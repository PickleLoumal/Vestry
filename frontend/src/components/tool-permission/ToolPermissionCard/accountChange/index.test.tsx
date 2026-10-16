import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProposalItemView } from '../../proposals/types'
import { AccountChangeProposal } from './index'
beforeEach(() => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
  )
})
afterEach(() => vi.unstubAllGlobals())
vi.mock('@/components/accounts/AccountCardThumbnail', () => ({
  AccountCardThumbnail: ({ account }: { account: { id: string } }) => (
    <span data-testid="real-card" data-account-id={account.id} />
  ),
}))
function item(action: string, fields: Record<string, unknown>): ProposalItemView {
  return {
    item_id: 'i',
    status: 'pending',
    action_type: 'account_change',
    display_order: 1,
    current_revision: {
      payload: { action, account_id: 'real-account', fields },
      details: { account_name: 'Daily', card_network: 'visa', card_last4: '3423' },
    },
  } as ProposalItemView
}
describe('Account change proposal', () => {
  it('shows the shared creation confirmation and keeps approval status inside it', () => {
    const proposal = item('create', {
      name: 'HSBC Visa',
      account_type: 'credit_card',
      currency_code: 'HKD',
      card_network: 'visa',
      card_last4: '1234',
      opening_balance: '-9007199254740993.01',
      credit_card: { closing_date: '2026-10-31', due_date: '2026-11-15' },
    })
    proposal.status = 'approved'
    render(<AccountChangeProposal item={proposal} />)
    expect(screen.getByRole('button', { name: 'Show back of HSBC Visa' })).toBeInTheDocument()
    expect(screen.getByText('Credit card')).toBeInTheDocument()
    expect(screen.getByText('9007199254740993.01 HKD')).toBeInTheDocument()
    expect(screen.getByText('Statement date')).toBeInTheDocument()
    expect(screen.getByText('Payment due date')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Account change details' })).toContainElement(
      screen.getByLabelText('Approved')
    )
    expect(screen.queryByText('credit_card')).not.toBeInTheDocument()
  })
  it('uses the real card identity and preserves exact amounts and nested fields', () => {
    render(
      <AccountChangeProposal
        item={item('update', {
          opening_balance: '9007199254740993.01',
          credit_card: { credit_limit: '1000.01' },
          card_last4: null,
        })}
      />
    )
    expect(screen.getByTestId('real-card').getAttribute('data-account-id')).toBe('real-account')
    expect(screen.getByText('Daily')).toBeTruthy()
    expect(screen.getByText('9007199254740993.01')).toBeTruthy()
    expect(screen.getByText('credit card · credit limit')).toBeTruthy()
    expect(screen.getByText('Clear')).toBeTruthy()
  })
  it('shows deletion without inventing editable fields', () => {
    render(<AccountChangeProposal item={item('delete', {})} />)
    expect(screen.getByText('Delete account')).toBeTruthy()
    expect(screen.queryByRole('textbox')).toBeNull()
  })
})
