import { describe, expect, it } from 'vitest'

import { formatCurrency } from './utils'

describe('formatCurrency', () => {
  it('preserves Intl rounding for non-zero display values', () => {
    expect(
      formatCurrency(1.005, 'HKD', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    ).toBe('1.01 HKD')
  })

  it('clamps tiny negative values that display as zero', () => {
    expect(
      formatCurrency(-0.0001, 'HKD', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    ).toBe('0.00 HKD')
  })
})
