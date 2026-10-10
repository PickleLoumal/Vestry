import { render as renderUI, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { ToolPermissionCard } from './ProposalCardHarness'
import { setupToolPermissionCardMocks } from './ToolPermissionCard.testSupport'

const render = (ui: ReactNode) =>
  renderUI(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  )

function paymentGroup(status = 'pending'): ProposalGroupView {
  return {
    group_id: 'group-card-payment',
    kind: 'credit_card_payment',
    status,
    title: 'Credit-card payment ready',
    summary: 'Pay the May statement',
    version: 4,
    items: [
      {
        item_id: 'item-card-payment',
        display_order: 1,
        action_type: 'pay_credit_card_statement',
        status,
        execution_result: null,
        current_revision: {
          revision_id: 'revision-card-payment',
          summary: 'Pay HSBC Pulse statement',
          status,
          details: {
            card_account_id: 'card-pulse',
            card_account: 'HSBC Pulse',
            card_network: 'visa',
            card_last4: '4242',
            mode: 'full',
            payment_kind: 'exact',
            payment_amount: '900.00',
            payment_currency: 'HKD',
            funding_account_id: 'funding-hsbc',
            funding_account: 'HSBC current',
            funding_amount: '810.00',
            funding_currency: 'CNY',
            payment_date: '2026-06-10',
            due_date: '2026-06-12',
          },
          impact_snapshot: {},
          payload: {},
        },
      },
    ],
  }
}

describe('ToolPermissionCard.creditCardPayment', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('still displays numeric amounts from older proposal snapshots', () => {
    const group = paymentGroup()
    Object.assign(group.items[0].current_revision.details, {
      payment_amount: 3387.39,
      funding_amount: 3387.39,
      funding_currency: 'HKD',
    })
    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct={false} />)
    expect(screen.getAllByLabelText('3,387.39 HKD')).toHaveLength(2)
  })

  it.each([null, '', ' ', 'invalid', 'Infinity', true])(
    'does not invent an amount for %s',
    (value) => {
      const group = paymentGroup()
      Object.assign(group.items[0].current_revision.details, {
        payment_amount: value,
        funding_amount: value,
      })
      render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct={false} />)
      expect(screen.queryByLabelText('0 HKD')).not.toBeInTheDocument()
      expect(screen.queryByLabelText('0 CNY')).not.toBeInTheDocument()
      expect(screen.getByText('—')).toBeInTheDocument()
    }
  )

  it('shows every captured financial term before approval', async () => {
    const approve = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={paymentGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={approve}
        onRejectProposalGroup={vi.fn()}
      />
    )

    expect(screen.queryByText('Credit-card payment')).not.toBeInTheDocument()
    expect(screen.queryByText('Memo')).not.toBeInTheDocument()
    expect(screen.queryByText('Pay the May statement')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /HSBC Pulse/ })).toContainElement(
      screen.getByRole('button', { name: 'Account HSBC Pulse' })
    )
    expect(screen.getByText('HSBC Pulse')).toBeInTheDocument()
    expect(screen.getByLabelText('900.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('810.00 CNY')).toBeInTheDocument()
    expect(screen.getByText('Full statement balance')).toBeInTheDocument()
    expect(screen.getByText('Exact remaining balance')).toBeInTheDocument()
    const fundingMention = screen.getByRole('button', { name: 'Account HSBC current' })
    expect(fundingMention).toBeEnabled()
    expect(fundingMention).toHaveAttribute('data-account-mention-id', 'funding-hsbc')
    const fundingRow = screen.getByText('Funding account').parentElement
    expect(fundingRow).toContainElement(fundingMention)
    expect(fundingRow?.parentElement?.firstElementChild).toBe(fundingRow)
    expect(screen.getByText('2026-06-10')).toBeInTheDocument()
    expect(screen.queryByText('Balance handling')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(approve).toHaveBeenCalledWith(42, 'group-card-payment', 4)
  })

  it.each(['approved', 'rejected'])('keeps immutable terms and one %s status after hydration', (status) => {
    render(
      <ToolPermissionCard proposalGroup={paymentGroup(status)} messageId={42} canAct={false} />
    )

    expect(screen.getByLabelText('900.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('810.00 CNY')).toBeInTheDocument()
    expect(screen.getByRole('status', { name: status === 'approved' ? 'Approved' : 'Rejected' })).toBeInTheDocument()
  })
})


describe('ToolPermissionCard.statementControl', () => {
  beforeEach(setupToolPermissionCardMocks)

  it.each([
    ['reminders', false, 'Disable statement reminders'],
    ['reminders', true, 'Enable statement reminders'],
    ['carry_forward', false, 'Disable carry forward'],
    ['carry_forward', true, 'Restore carry forward'],
  ] as const)('renders %s=%s as an approval, without payment fields', async (control, enabled, action) => {
    const group = paymentGroup()
    group.kind = 'credit_card_statement_control'
    group.title = action
    group.summary = ''
    group.items[0].action_type = 'set_credit_card_statement_control'
    group.items[0].current_revision.details = {
      account_id: 'card-pulse', account_name: 'HSBC Pulse',
      closing_date: '2026-10-06', due_date: '2026-11-02', control, enabled,
    }
    const approve = vi.fn()
    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct
      onApproveProposalGroup={approve} onRejectProposalGroup={vi.fn()} />)
    expect(screen.getByRole('region', { name: 'Statement control' })).toHaveTextContent(action)
    expect(screen.getByRole('region', { name: 'Statement control' })).toHaveTextContent(
      'Statement 2026-10-06 · Due 2026-11-02'
    )
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /HSBC Pulse/ })).toBeInTheDocument()
    expect(screen.queryByText('Memo')).not.toBeInTheDocument()
    expect(screen.queryByText('Payment type')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(approve).toHaveBeenCalledWith(42, 'group-card-payment', 4)
  })
})
