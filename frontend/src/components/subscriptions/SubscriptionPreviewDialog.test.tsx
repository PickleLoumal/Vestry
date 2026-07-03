import type { SubscriptionChargeStats } from '@/components/subscriptions/ledger'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { SubscriptionPreviewDialog } from './SubscriptionPreviewDialog'

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  return {
    id: 'sub_1',
    name: 'Anytime Fitness',
    amount: 475,
    currency: 'HKD',
    frequency: 'monthly',
    billing_anchor_date: '2026-06-01',
    next_due_date: '2026-07-01',
    created_at: '2026-05-01T00:00:00Z',
    paid_occurrence_dates: ['2026-06-01'],
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

function buildStats(): SubscriptionChargeStats {
  return {
    charges: [
      {
        date: '2026-06-01',
        amount: 475,
        currency: 'HKD',
        drift: 0,
        driftPct: 0,
        transaction: {
          id: 'tx_1',
          type: 'expense',
          amount: 475,
          amount_base: 475,
          reporting_currency: 'HKD',
          currency: 'HKD',
          description: 'Anytime Fitness',
          date: '2026-06-01',
          source_account: 'HSBC Visa',
          source_account_id: 'acct_1',
          destination_account: '',
          entry_kind: 'subscription_charge',
        },
      },
    ],
    lastCharge: null,
    paidYearToDate: 475,
    paidLifetime: 475,
    driftLevel: 'none',
    daysSinceLastCharge: 0,
  }
}

describe('SubscriptionPreviewDialog', () => {
  it('renders a subscription preview with recent ledger transactions before opening detail', () => {
    const onOpenDetail = vi.fn()

    render(
      <SubscriptionPreviewDialog
        open
        subscription={buildSubscription()}
        stats={buildStats()}
        isLoadingCharges={false}
        accountName="HSBC Visa"
        onOpenChange={vi.fn()}
        onOpenDetail={onOpenDetail}
      />
    )

    expect(screen.getByRole('dialog', { name: 'Anytime Fitness preview' })).toBeInTheDocument()
    expect(screen.getAllByText('HK$475').length).toBeGreaterThan(0)
    expect(screen.getByText('Monthly')).toBeInTheDocument()
    expect(screen.getByText('Next charge')).toBeInTheDocument()
    expect(screen.getByText('Account')).toBeInTheDocument()
    expect(screen.getByText('Tags')).toBeInTheDocument()
    expect(screen.getByText('Recent transactions')).toBeInTheDocument()
    expect(screen.getAllByText(/HSBC Visa/).length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Open Anytime Fitness details' }))

    expect(onOpenDetail).toHaveBeenCalledTimes(1)
  })
})
