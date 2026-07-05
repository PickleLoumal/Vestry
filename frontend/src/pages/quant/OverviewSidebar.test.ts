import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import {
  buildDueDateMap,
  resolveSubscriptionAmountDisplay,
  subscriptionsForDate,
} from './OverviewSidebar'

const FX_RATES: MarketQuote[] = [
  {
    symbol: 'USDHKD',
    label: 'USD/HKD',
    price: 7.8,
  },
  {
    symbol: 'CNYHKD',
    label: 'CNY/HKD',
    price: 1.08,
  },
]

function buildSubscription(overrides: Partial<SubscriptionResponse> = {}): SubscriptionResponse {
  return {
    id: 'sub_readwise',
    name: 'Readwise',
    amount: 6.5,
    currency: 'USD',
    frequency: 'monthly',
    billing_anchor_date: '2026-07-08',
    next_due_date: '2026-08-08',
    created_at: '2026-07-01T00:00:00Z',
    paid_occurrence_dates: [],
    category_id: null,
    account_id: 'acct_1',
    tags: [],
    auto_post: true,
    active: true,
    ...overrides,
  }
}

describe('resolveSubscriptionAmountDisplay', () => {
  it('uses the reporting currency as the main amount and keeps foreign source amount as secondary', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 17, currency: 'USD' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: 132.6,
      mainCurrency: 'HKD',
      originalAmount: 17,
      originalCurrency: 'USD',
      showOriginal: true,
      isFxPending: false,
    })
  })

  it('does not duplicate the original amount when the source is already the reporting currency', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 88, currency: 'hkd' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: 88,
      mainCurrency: 'HKD',
      showOriginal: false,
      isFxPending: false,
    })
  })

  it('marks missing foreign exchange rates as pending without inventing a base amount', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 20, currency: 'EUR' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: null,
      mainCurrency: 'HKD',
      originalAmount: 20,
      originalCurrency: 'EUR',
      showOriginal: true,
      isFxPending: true,
    })
  })
})

describe('overview subscription payment dates', () => {
  it('includes paid occurrence dates in calendar buckets and selected-day rows', () => {
    const paidSubscription = buildSubscription({
      paid_occurrence_dates: ['2026-07-08'],
    })
    const futureSubscription = buildSubscription({
      id: 'sub_youtube',
      name: 'YouTube',
      next_due_date: '2026-07-12',
    })

    const dueDateMap = buildDueDateMap(
      [paidSubscription, futureSubscription],
      new Date(2026, 6, 1)
    )

    expect(dueDateMap.get('2026-07-08')?.map((item) => item.name)).toEqual(['Readwise'])
    expect(dueDateMap.get('2026-07-12')?.map((item) => item.name)).toEqual(['YouTube'])
    expect(
      subscriptionsForDate([paidSubscription, futureSubscription], '2026-07-08').map(
        (item) => item.name
      )
    ).toEqual(['Readwise'])
  })
})
