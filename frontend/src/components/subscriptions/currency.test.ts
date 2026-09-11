import type { MarketQuote } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import {
  convertDisplayMoneyAmount,
  convertMoneyAmount,
  summarizeConvertedMoney,
  summarizeConvertedSubscriptionPeriod,
} from './currency'
import { buildSubscriptionFixture } from './testFixtures'

const fxRates: MarketQuote[] = [
  { symbol: 'HKD=X', label: 'USD/HKD', price: 7.8, change_percent: 0, trend: 'flat' },
  { symbol: 'CNYHKD=X', label: 'CNY/HKD', price: 1.1, change_percent: 0, trend: 'flat' },
]

describe('subscription currency conversion', () => {
  it('uses offline direct, inverse and cross rates until a live quote arrives', () => {
    expect(convertDisplayMoneyAmount(200, 'USD', 'HKD', undefined)).toBeCloseTo(1568.245)
    expect(convertDisplayMoneyAmount(9.1068, 'HKD', 'EUR', [])).toBeCloseTo(1)
    expect(convertDisplayMoneyAmount(1.1614, 'USD', 'JPY', [])).toBeCloseTo(179.2)
    expect(convertDisplayMoneyAmount(200, 'USD', 'HKD', fxRates)).toBeCloseTo(1560)
  })

  it('ignores invalid live prices and keeps offline estimates out of execution conversion', () => {
    for (const price of [null, 0, -1, Number.NaN]) {
      const quotes: MarketQuote[] = [{ symbol: 'USDHKD', label: 'USD/HKD', price }]
      expect(convertDisplayMoneyAmount(200, 'USD', 'HKD', quotes)).toBeCloseTo(1568.245)
      expect(convertMoneyAmount(200, 'USD', 'HKD', quotes)).toBeNull()
    }
    expect(convertDisplayMoneyAmount(1, 'XAU', 'HKD', [])).toBeNull()
  })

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
        { amount: 5, currency: 'XAU' },
      ],
      'HKD',
      fxRates,
      (item) => item.amount,
      (item) => item.currency
    )

    expect(summary.amount).toBeCloseTo(306.82)
    expect(summary.convertedCount).toBe(3)
    expect(summary.missingCurrencies).toEqual(['XAU'])
  })

  it('normalizes subscription cadence before converting to the reporting currency', () => {
    const summary = summarizeConvertedSubscriptionPeriod(
      [
        buildSubscriptionFixture({ amount: 12, currency: 'USD' }),
        buildSubscriptionFixture({
          id: 'sub_2',
          amount: 120,
          currency: 'HKD',
          schedule: {
            ...buildSubscriptionFixture().schedule,
            frequency: 'yearly',
          },
        }),
      ],
      'HKD',
      fxRates,
      'monthly'
    )

    expect(summary.amount).toBeCloseTo(103.6)
    expect(summary.convertedCount).toBe(2)
  })
})
