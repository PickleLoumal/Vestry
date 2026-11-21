import { buildSubscriptionFixture } from '@/components/subscriptions/testFixtures'
import type { MarketQuote, SubscriptionOccurrenceResponse } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import {
  buildDueDateMap,
  resolveSubscriptionAmountDisplay,
  subscriptionPaymentDateLabel,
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

describe('resolveSubscriptionAmountDisplay', () => {
  it('retains canonical decimal occurrence amounts until display conversion', () => {
    expect(resolveSubscriptionAmountDisplay({ amount: '258.25', currency: 'HKD' }, 'HKD', []))
      .toMatchObject({ mainAmount: '258.25', originalAmount: '258.25', showOriginal: false })
    const converted = resolveSubscriptionAmountDisplay({ amount: '17.25', currency: 'USD' }, 'HKD', FX_RATES)
    expect(converted).toMatchObject({ originalAmount: '17.25', showOriginal: true })
    expect(converted.mainAmount).toBeCloseTo(134.55, 2)
  })

  it('uses the reporting currency as the main amount and keeps foreign source amount as secondary', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 17, currency: 'USD' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: 132.6,
      mainCurrency: 'HKD',
      originalAmount: 17,
      originalCurrency: 'USD',
      showOriginal: true,
    })
  })

  it('does not duplicate the original amount when the source is already the reporting currency', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 88, currency: 'hkd' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: 88,
      mainCurrency: 'HKD',
      showOriginal: false,
    })
  })

  it('uses offline reference rates while live FX is unavailable', () => {
    expect(
      resolveSubscriptionAmountDisplay({ amount: 20, currency: 'EUR' }, 'HKD', FX_RATES)
    ).toMatchObject({
      mainAmount: 182.136,
      mainCurrency: 'HKD',
      originalAmount: 20,
      originalCurrency: 'EUR',
      showOriginal: true,
    })
  })
})

describe('overview subscription payment dates', () => {
  it('formats the real payment occurrence date with an ordinal day and full month', () => {
    expect(subscriptionPaymentDateLabel('2026-08-20')).toBe('20th, August')
    expect(subscriptionPaymentDateLabel('2026-08-21')).toBe('21st, August')
    expect(subscriptionPaymentDateLabel('2026-08-22')).toBe('22nd, August')
    expect(subscriptionPaymentDateLabel('2026-08-23')).toBe('23rd, August')
  })

  it('fails closed when the runtime occurrence payload is not an array', () => {
    const subscription = buildSubscriptionFixture({ id: 'sub_runtime_shape' })

    expect(() =>
      buildDueDateMap(
        [subscription],
        { items: [] } as unknown as SubscriptionOccurrenceResponse[],
        new Date(2026, 7, 1)
      )
    ).not.toThrow()
  })

  it('uses canonical occurrence facts for calendar buckets and selected-day rows', () => {
    const overdueSubscription = buildSubscriptionFixture({
      id: 'sub_readwise',
      name: 'Readwise',
      amount: 6.5,
      currency: 'USD',
      next_due_date: '2026-08-08',
    })
    const futureSubscription = buildSubscriptionFixture({
      id: 'sub_youtube',
      name: 'YouTube',
      next_due_date: '2026-07-12',
    })
    const occurrences: SubscriptionOccurrenceResponse[] = [
      {
        subscription_id: overdueSubscription.id,
        subscription_name: overdueSubscription.name,
        occurrence_key: 'subscription:sub_readwise:revision_1:2026-07-08',
        schedule_revision_id: 'revision_1',
        due_date: '2026-07-08',
        amount: overdueSubscription.amount,
        currency: overdueSubscription.currency,
        account_id: overdueSubscription.account_id,
        category_id: null,
        tags: [],
      },
      {
        subscription_id: futureSubscription.id,
        subscription_name: futureSubscription.name,
        occurrence_key: 'subscription:sub_youtube:revision_1:2026-07-12',
        schedule_revision_id: 'revision_1',
        due_date: '2026-07-12',
        amount: futureSubscription.amount,
        currency: futureSubscription.currency,
        account_id: futureSubscription.account_id,
        category_id: null,
        tags: [],
      },
    ]

    const dueDateMap = buildDueDateMap(
      [overdueSubscription, futureSubscription],
      occurrences,
      new Date(2026, 6, 1)
    )

    expect(dueDateMap.get('2026-07-08')?.map((item) => item.name)).toEqual(['Readwise'])
    expect(dueDateMap.get('2026-07-12')?.map((item) => item.name)).toEqual(['YouTube'])
    expect(
      subscriptionsForDate(
        [overdueSubscription, futureSubscription],
        occurrences,
        '2026-07-08'
      ).map((item) => item.name)
    ).toEqual(['Readwise'])
  })
})
