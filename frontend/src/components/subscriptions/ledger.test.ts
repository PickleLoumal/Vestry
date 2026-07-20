import type { TransactionResponse } from '@/components/transactions/types'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computeSubscriptionStats } from './ledger'

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  return {
    id: 'sub_codex',
    name: 'Codex',
    amount: 100,
    currency: 'USD',
    frequency: 'monthly',
    billing_anchor_date: '2026-06-03',
    next_due_date: '2026-08-03',
    created_at: '2026-05-01T00:00:00Z',
    paid_occurrence_dates: [],
    category_id: null,
    account_id: 'acct_visa_gold',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

function buildTransaction(overrides: Partial<TransactionResponse> = {}): TransactionResponse {
  return {
    id: 'tx_codex_july',
    type: 'expense',
    amount: 780,
    currency: 'HKD',
    amount_base: 780,
    reporting_currency: 'HKD',
    original_amount: 100,
    original_currency: 'USD',
    settled_amount: 780,
    settled_currency: 'HKD',
    description: 'Codex',
    date: '2026-07-03',
    source_account: 'Visa Gold',
    source_account_id: 'acct_visa_gold',
    destination_account: '',
    entry_kind: 'subscription_charge',
    subscription_id: 'sub_codex',
    tags: ['Fixed Expenses'],
    ...overrides,
  }
}

describe('computeSubscriptionStats', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-03T12:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('matches explicit subscription links even when the settled transaction currency differs', () => {
    const stats = computeSubscriptionStats(buildSubscription(), [buildTransaction()], 'Asia/Hong_Kong')

    expect(stats.charges).toHaveLength(1)
    expect(stats.charges[0]).toMatchObject({
      amount: 100,
      currency: 'USD',
      drift: 0,
      driftPct: 0,
      date: '2026-07-03',
    })
    expect(stats.paidYearToDate).toBe(100)
    expect(stats.paidLifetime).toBe(100)
    expect(stats.driftLevel).toBe('none')
  })

  it('does not fall back to name matching when a transaction links to another subscription', () => {
    const stats = computeSubscriptionStats(
      buildSubscription(),
      [
        buildTransaction({
          id: 'tx_other_subscription',
          subscription_id: 'sub_other',
          currency: 'USD',
          amount: 100,
          original_amount: null,
          original_currency: null,
        }),
      ],
      'Asia/Hong_Kong'
    )

    expect(stats.charges).toHaveLength(0)
    expect(stats.paidYearToDate).toBe(0)
    expect(stats.paidLifetime).toBe(0)
  })
})
