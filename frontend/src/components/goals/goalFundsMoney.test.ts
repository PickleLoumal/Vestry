import { describe, expect, it } from 'vitest'

import { goalCurrencyFractionDigits, goalMoneyOptions } from './goalFundsMoney'

describe('goal funds currency precision', () => {
  it('uses ISO currency minor units for editable FX settlements', () => {
    expect(goalCurrencyFractionDigits('JPY')).toBe(0)
    expect(goalCurrencyFractionDigits('HKD')).toBe(2)
    expect(goalCurrencyFractionDigits('KWD')).toBe(3)
    expect(goalCurrencyFractionDigits('CLF')).toBe(4)
    expect(goalMoneyOptions('JPY')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 0 })
    expect(goalMoneyOptions('KWD')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 3 })
    expect(goalMoneyOptions('CLF')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 4 })
  })
})
