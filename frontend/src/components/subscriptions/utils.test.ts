import { describe, expect, it } from 'vitest'
import { buildSubscriptionFixture } from './testFixtures'
import { collectUpcomingBills, formatMoney } from './utils'

describe('subscription money formatting', () => {
  it('keeps currency symbols attached to the amount', () => {
    expect(formatMoney(312, 'HKD')).toBe('HK$312')
    expect(formatMoney(20, 'USD')).toBe('US$20')
  })
})

describe('subscription upcoming bills', () => {
  it('uses the backend-projected next due date', () => {
    const bills = collectUpcomingBills(
      [buildSubscriptionFixture({ next_due_date: '2026-06-10' })],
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
