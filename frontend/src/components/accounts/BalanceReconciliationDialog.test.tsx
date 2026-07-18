import { describe, expect, it } from 'vitest'

import { resolveBalanceAdjustment } from './BalanceReconciliationDialog'

describe('resolveBalanceAdjustment', () => {
  it('reports increases and decreases from the original signed balance', () => {
    expect(resolveBalanceAdjustment(-930, '-800', 'HKD')).toEqual({
      direction: 'increase',
      amount: 130,
    })
    expect(resolveBalanceAdjustment(-930, '-1000', 'HKD')).toEqual({
      direction: 'decrease',
      amount: 70,
    })
  })

  it('hides the preview for unchanged or invalid input', () => {
    expect(resolveBalanceAdjustment(-930, '-930.00', 'HKD')).toBeNull()
    expect(resolveBalanceAdjustment(-930, 'not-a-number', 'HKD')).toBeNull()
  })
})
