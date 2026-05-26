import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { describe, expect, it } from 'vitest'
import { collectUpcomingBills, formatMoney } from './utils'

describe('subscription money formatting', () => {
  it('keeps currency symbols attached to the amount', () => {
    expect(formatMoney(312, 'HKD')).toBe('HK$312')
    expect(formatMoney(20, 'USD')).toBe('US$20')
  })
})

describe('subscription upcoming bills', () => {
  it('uses backend-computed next due dates instead of billing anchors', () => {
    const bills = collectUpcomingBills(
      [
        {
          id: 'sub_1',
          name: 'Service',
          amount: 10,
          currency: 'HKD',
          frequency: 'monthly',
          billing_anchor_date: '2026-05-03',
          next_due_date: '2026-06-10',
          created_at: '2026-05-01T00:00:00Z',
          paid_occurrence_dates: [],
          category_id: null,
          account_id: 'acct_1',
          tags: [],
          auto_post: true,
          active: true,
        } satisfies SubscriptionResponse,
      ],
      30,
      new Date('2026-06-01T00:00:00')
    )

    expect(bills).toEqual([
      expect.objectContaining({
        dueDateISO: '2026-06-10',
        daysFromToday: 9,
      }),
    ])
  })
})
