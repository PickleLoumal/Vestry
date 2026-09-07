import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { ToolPermissionCard } from '../ToolPermissionCard'
import { setupToolPermissionCardMocks } from './ToolPermissionCard.testSupport'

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
            card_account: 'HSBC Pulse',
            card_network: 'visa',
            card_last4: '4242',
            mode: 'full',
            payment_kind: 'exact',
            payment_amount: '900.00',
            payment_currency: 'HKD',
            funding_account: 'HSBC current',
            funding_amount: '810.00',
            funding_currency: 'CNY',
            payment_date: '2026-06-10',
            due_date: '2026-06-12',
            over_under_decision: null,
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

    expect(screen.getByText('Credit-card payment')).toBeInTheDocument()
    expect(screen.getByText('HSBC Pulse')).toBeInTheDocument()
    expect(screen.getByLabelText('900 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('810 CNY')).toBeInTheDocument()
    expect(screen.getByText('Full statement balance')).toBeInTheDocument()
    expect(screen.getByText('Exact remaining balance')).toBeInTheDocument()
    expect(screen.getByText('HSBC current')).toBeInTheDocument()
    expect(screen.getByText('2026-06-10')).toBeInTheDocument()
    expect(screen.getByText('No adjustment')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(approve).toHaveBeenCalledWith(42, 'group-card-payment', 4)
  })

  it('keeps the immutable approved terms visible after hydration', () => {
    render(
      <ToolPermissionCard proposalGroup={paymentGroup('approved')} messageId={42} canAct={false} />
    )

    expect(screen.getByLabelText('900 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('810 CNY')).toBeInTheDocument()
    expect(screen.getByRole('status', { name: 'Approved' })).toBeInTheDocument()
  })
})
