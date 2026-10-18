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

  it('formats Decimal strings without numeric conversion, rounding, or precision loss', () => {
    expect(
      moneyDisplayString('12345678901234567890.123400', 'USD', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    ).toBe('12,345,678,901,234,567,890.123400 USD')
    expect(moneyDisplayString('-7', 'HKD', { minimumFractionDigits: 2 })).toBe('-7.00 HKD')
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

  it('keeps MoneyParts typography when animated via NumberFlow + currency sibling', () => {
    const { container } = render(
      <MoneyParts
        amount={25800}
        currency="HKD"
        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
        animated
        currencyClassName="text-zinc-900"
      />
    )

    const flow = container.querySelector('number-flow-react')
    expect(flow).toBeTruthy()
    expect(flow?.className).toContain('[font-weight:inherit]')
    expect(flow?.className).toContain('[letter-spacing:inherit]')
    expect(flow?.className).toContain('[&::part(fraction)]:text-[0.78em]')
    expect(flow?.className).not.toContain('[&::part(suffix)]')

    const root = screen.getByLabelText('25,800.00 HKD')
    // Root must not force inherit — that would override `vestry-type-money` on itself.
    expect(root.className).not.toContain('[font-weight:inherit]')
    expect(root.className).not.toContain('[letter-spacing:inherit]')

    const currency = container.querySelector('span.text-\\[0\\.78em\\]')
    expect(currency?.textContent).toBe('HKD')
    expect(currency?.className).toContain('tracking-normal')
    expect(currency?.className).not.toContain('font-normal')
    expect(currency?.className).toContain('text-zinc-900')
  })

  it('applies vestry-type-money on the MoneyParts root without inherit override', () => {
    const { container } = render(
      <MoneyParts amount={25000} currency="HKD" className="vestry-type-money" />
    )

    const root = screen.getByLabelText('25,000 HKD')
    expect(root.className).toContain('vestry-type-money')
    expect(root.className).toContain('whitespace-nowrap')
    expect(root.className).not.toContain('tabular-nums')
    expect(root.className).not.toContain('[font-weight:inherit]')
    expect(root.className).not.toContain('[letter-spacing:inherit]')

    const integer = root.querySelector(':scope > span')
    expect(integer?.textContent).toBe('25,000')

    const currency = container.querySelector('span.text-\\[0\\.78em\\]')
    expect(currency?.className).toContain('tracking-normal')
    expect(currency?.className).not.toContain('font-normal')
  })
})
