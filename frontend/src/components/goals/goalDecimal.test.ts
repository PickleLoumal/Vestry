import { compareDecimals, divideDecimals } from '@/lib/decimal'
import { describe, expect, it } from 'vitest'
import {
  addGoalDecimals,
  formatGoalDecimalExact,
  formatGoalDecimalInput,
  formatGoalDecimalValue,
  multiplyGoalDecimals,
  normalizeGoalDecimal,
  normalizeGoalDecimalPrecision,
  roundGoalDecimal,
} from './goalDecimal'

describe('Goal decimal identity', () => {
  it('normalizes decimal strings without a binary float conversion', () => {
    expect(normalizeGoalDecimal('0009007199254740993.1200')).toBe('9007199254740993.12')
    expect(normalizeGoalDecimal('-.5000')).toBe('-0.5')
    expect(normalizeGoalDecimal('1e-8')).toBeNull()
    expect(normalizeGoalDecimalPrecision('900719925474099312345.1200', 2)).toBe(
      '900719925474099312345.12'
    )
    expect(normalizeGoalDecimalPrecision('1.001', 2)).toBeNull()
    expect(normalizeGoalDecimalPrecision('123456789012345678901234', 6, 24)).toBe(
      '123456789012345678901234'
    )
    expect(normalizeGoalDecimalPrecision('1234567890123456789012345', 6, 24)).toBeNull()
  })

  it('compares and adds values beyond Number safe integer precision', () => {
    expect(compareDecimals('9007199254740993.01', '9007199254740993')).toBe(1)
    expect(addGoalDecimals('9007199254740993.01', '0.09')).toBe('9007199254740993.1')
  })

  it('formats large and high-precision values without binary-float rounding', () => {
    expect(formatGoalDecimalExact('9007199254740993.123456')).toBe('9,007,199,254,740,993.123456')
    expect(formatGoalDecimalValue('9007199254740993.123456', 'HKD')).toBe(
      '9,007,199,254,740,993.123456 HKD'
    )
    expect(formatGoalDecimalValue('-0.000001', 'percent')).toBe('-0.000001%')
    expect(formatGoalDecimalValue('1.2300', 'months', { monthsLabel: 'mo' })).toBe('1.2300 mo')
  })

  it('groups an in-progress amount without changing its decimal identity', () => {
    expect(formatGoalDecimalInput('20000')).toBe('20,000')
    expect(formatGoalDecimalInput('-9007199254740993.')).toBe('-9,007,199,254,740,993.')
  })

  it('derives settlement values with explicit decimal rounding', () => {
    expect(multiplyGoalDecimals('1000', '18.912345', 0)).toBe('18912')
    expect(divideDecimals('19000', '1000', 10)).toBe('19')
  })

  it('rounds display values exactly to two decimal places', () => {
    expect(roundGoalDecimal('5.445', 2)).toBe('5.45')
    expect(roundGoalDecimal('-44.67161040787623066104078759', 2)).toBe('-44.67')
    expect(roundGoalDecimal('9007199254740993.125', 2)).toBe('9007199254740993.13')
  })
})
