import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import {
  MoneyParts,
  moneyDisplayString,
  normalizeMoneyCurrency,
  splitMoneyDisplayValue,
} from './MoneyParts'

describe('MoneyParts', () => {
  it('normalizes common currency symbols into suffix currency codes', () => {
    expect(normalizeMoneyCurrency('HK$')).toBe('HKD')
    expect(normalizeMoneyCurrency('US$')).toBe('USD')
    expect(normalizeMoneyCurrency('CN¥')).toBe('CNY')
    expect(normalizeMoneyCurrency('hkd')).toBe('HKD')
  })

  it('formats money as amount followed by normalized currency code', () => {
    expect(moneyDisplayString(88, 'HK$')).toBe('88 HKD')
    expect(moneyDisplayString(7, 'US$')).toBe('7 USD')
    expect(moneyDisplayString(20, 'CN¥')).toBe('20 CNY')
    expect(moneyDisplayString(2167.8, 'hkd', { minimumFractionDigits: 2 })).toBe('2,167.80 HKD')
  })

  it('renders the split value with one accessible money label', () => {
    render(<MoneyParts amount={475.25} currency="HK$" options={{ minimumFractionDigits: 2 }} />)

    expect(screen.getByLabelText('475.25 HKD')).toBeInTheDocument()
    expect(splitMoneyDisplayValue('475.25 HKD')).toMatchObject({
      integer: '475',
      fraction: '.25',
      currency: 'HKD',
    })
  })
})
