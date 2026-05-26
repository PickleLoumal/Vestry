import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import {
  convertMoneyAmount,
  summarizeConvertedMoney,
  summarizeConvertedSubscriptionPeriod,
} from './currency'

const fxRates: MarketQuote[] = [
  { symbol: 'HKD=X', label: 'USD/HKD', price: 7.8, change_percent: 0, trend: 'flat' },
  { symbol: 'CNYHKD=X', label: 'CNY/HKD', price: 1.1, change_percent: 0, trend: 'flat' },
]

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  return {
    id: 'sub_1',
    name: 'Service',
    amount: 10,
    currency: 'USD',
    frequency: 'monthly',
    billing_anchor_date: '2026-05-03',
    next_due_date: '2026-06-03',
    created_at: '2026-05-01T00:00:00Z',
    paid_occurrence_dates: [],
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

describe('subscription currency conversion', () => {
  it('converts direct, inverse, and HKD-hub pairs from market FX rates', () => {
    expect(convertMoneyAmount(20, 'USD', 'HKD', fxRates)).toBeCloseTo(156)
    expect(convertMoneyAmount(78, 'HKD', 'USD', fxRates)).toBeCloseTo(10)
    expect(convertMoneyAmount(78, 'CNY', 'USD', fxRates)).toBeCloseTo(11)
  })

  it('summarizes converted totals and reports currencies without a rate', () => {
    const summary = summarizeConvertedMoney(
      [
        { amount: 20, currency: 'USD' },
        { amount: 100, currency: 'HKD' },
        { amount: 1000, currency: 'JPY' },
      ],
      'HKD',
      fxRates,
      (item) => item.amount,
      (item) => item.currency
    )

    expect(summary.amount).toBeCloseTo(256)
    expect(summary.convertedCount).toBe(2)
    expect(summary.missingCurrencies).toEqual(['JPY'])
  })

  it('normalizes subscription cadence before converting to the reporting currency', () => {
    const summary = summarizeConvertedSubscriptionPeriod(
      [
        buildSubscription({ amount: 12, currency: 'USD', frequency: 'monthly' }),
        buildSubscription({ id: 'sub_2', amount: 120, currency: 'HKD', frequency: 'yearly' }),
      ],
      'HKD',
      fxRates,
      'monthly'
    )

    expect(summary.amount).toBeCloseTo(103.6)
    expect(summary.convertedCount).toBe(2)
  })
})
