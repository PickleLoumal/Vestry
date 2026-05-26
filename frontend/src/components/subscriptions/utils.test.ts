import { describe, expect, it } from 'vitest'
import { formatMoney } from './utils'

describe('subscription money formatting', () => {
  it('keeps currency symbols attached to the amount', () => {
    expect(formatMoney(312, 'HKD')).toBe('HK$312')
    expect(formatMoney(20, 'USD')).toBe('US$20')
  })
})
