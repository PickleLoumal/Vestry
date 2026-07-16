import { describe, expect, it } from 'vitest'

import { goalCurrencyFractionDigits, goalMoneyOptions, quantizeGoalMoney } from './goalFundsMoney'

describe('goal funds currency precision', () => {
  it('uses ISO currency minor units for editable FX settlements', () => {
    expect(goalCurrencyFractionDigits('JPY')).toBe(0)
    expect(goalCurrencyFractionDigits('HKD')).toBe(2)
    expect(goalCurrencyFractionDigits('KWD')).toBe(3)
    expect(goalCurrencyFractionDigits('CLF')).toBe(4)
    expect(quantizeGoalMoney(101.5555, 'JPY')).toBe(102)
    expect(quantizeGoalMoney(101.5555, 'HKD')).toBe(101.56)
    expect(quantizeGoalMoney(101.5555, 'KWD')).toBe(101.556)
    expect(quantizeGoalMoney(101.55555, 'CLF')).toBe(101.5556)
    expect(goalMoneyOptions('JPY')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 0 })
    expect(goalMoneyOptions('KWD')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 3 })
    expect(goalMoneyOptions('CLF')).toEqual({ minimumFractionDigits: 0, maximumFractionDigits: 4 })
  })
})
