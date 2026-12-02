import type { SubscriptionChargeStats } from '@/components/subscriptions/ledger'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { SubscriptionPreviewDialog } from './SubscriptionPreviewDialog'
import { buildSubscriptionFixture } from './testFixtures'

function buildStats(): SubscriptionChargeStats {
  return {
    charges: [
      {
        date: '2026-06-01',
        amount: 475,
        currency: 'HKD',
        drift: 25,
        driftPct: 0.05,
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
    paidYearCount: 1,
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
        subscription={buildSubscriptionFixture({
          name: 'Anytime Fitness',
          amount: 475,
          next_due_date: '2026-07-01',
          as_of: '2026-06-01',
        })}
        stats={buildStats()}
        accountName="HSBC Visa"
        onOpenChange={vi.fn()}
        onOpenDetail={onOpenDetail}
      />
    )

    expect(screen.getByRole('dialog', { name: 'Anytime Fitness' })).toHaveClass('font-sans')
    expect(screen.getByRole('dialog', { name: 'Anytime Fitness' })).not.toHaveClass(
      'vestry-compact-typography',
      'vestry-overview-typography'
    )
    const moneyValues = screen.getAllByLabelText('475 HKD')
    expect(moneyValues).toHaveLength(3)
    expect(moneyValues.every((value) => value.classList.contains('normal-nums'))).toBe(true)
    expect(moneyValues.some((value) => value.classList.contains('tabular-nums'))).toBe(false)
    expect(
      moneyValues.some((value) => value.parentElement?.classList.contains('vestry-type-money'))
    ).toBe(true)
    expect(screen.queryByText('HK$475')).not.toBeInTheDocument()
    expect(screen.getByText(/Monthly/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    expect(screen.getByText('Automatic posting')).toBeInTheDocument()
    expect(screen.queryByText('JUL')).not.toBeInTheDocument()
    expect(screen.getByText('Next charge')).toBeInTheDocument()
    expect(screen.getByText('Account')).toBeInTheDocument()
    expect(screen.getByText('Tags')).toBeInTheDocument()
    expect(screen.getByLabelText('1 recurring charge this year')).toHaveClass(
      'bg-emerald-soft',
      'text-emerald-ink'
    )
    expect(screen.queryByText('Recent transactions')).not.toBeInTheDocument()
    expect(screen.getAllByText(/HSBC Visa/).length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Open Anytime Fitness details' }))

    expect(onOpenDetail).toHaveBeenCalledTimes(1)
  })
})
