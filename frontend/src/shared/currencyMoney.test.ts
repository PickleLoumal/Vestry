import { describe, expect, it } from 'vitest'

import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMinorUnits,
  currencyTolerance,
  formatCurrencyAmountForWire,
  groupCurrencyAmountInput,
} from './currencyMoney'

describe('currency money metadata', () => {
  it('uses ISO 4217 minor units for editable account amounts', () => {
    expect(currencyMinorUnits('JPY')).toBe(0)
    expect(currencyMinorUnits('HKD')).toBe(2)
    expect(currencyMinorUnits('KWD')).toBe(3)
    expect(currencyMinorUnits('CLF')).toBe(4)
    expect(currencyInputStep('JPY')).toBe('1')
    expect(currencyInputStep('KWD')).toBe('0.001')
    expect(currencyTolerance('CLF')).toBe(0.00005)
  })

  it('rejects excess precision instead of silently rounding', () => {
    expect(currencyAmountInputToWire('100.5', 'JPY')).toBeNull()
    expect(currencyAmountInputToWire('1.234', 'KWD')).toBe('1.234')
    expect(currencyAmountInputToWire('1.2345', 'CLF')).toBe('1.2345')
    expect(currencyAmountInputToWire('1.2345', 'KWD')).toBeNull()
  })

  it('formats stale-balance snapshots without losing minor units', () => {
    expect(formatCurrencyAmountForWire(100, 'JPY')).toBe('100')
    expect(formatCurrencyAmountForWire(1.234, 'KWD')).toBe('1.234')
    expect(formatCurrencyAmountForWire(1.2345, 'CLF')).toBe('1.2345')
  })
})

it.each([
  ['10000.00', '10,000.00'],
  ['1,234,567.000', '1,234,567.000'],
  ['1234.', '1,234.'],
  ['.0', '.0'],
  ['', ''],
  ['-1234.00', '-1,234.00'],
  ['invalid', 'invalid'],
])('groups draft %s without changing its precision', (draft, grouped) => {
  expect(groupCurrencyAmountInput(draft)).toBe(grouped)
})
