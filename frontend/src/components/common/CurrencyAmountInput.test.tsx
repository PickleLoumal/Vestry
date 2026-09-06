import { createRef } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { CurrencyAmountInput } from './CurrencyAmountInput'

describe('CurrencyAmountInput', () => {
  it('keeps compact amount entry precise and forwards focus, blur, and validity state', () => {
    const ref = createRef<HTMLInputElement>()
    const change = vi.fn()
    const blur = vi.fn()
    render(
      <CurrencyAmountInput
        id="compact-balance"
        size="sm"
        amount="-120.005"
        currency="hkd"
        amountInputRef={ref}
        amountAriaInvalid
        required
        onAmountChange={change}
        onAmountBlur={blur}
      />
    )
    const input = screen.getByRole('textbox', { name: 'Amount' })
    expect(ref.current).toBe(input)
    expect(input).toHaveValue('-120.005')
    expect(input).toBeRequired()
    expect(input).toHaveAttribute('aria-invalid', 'true')
    ref.current?.focus()
    expect(input).toHaveFocus()
    fireEvent.change(input, { target: { value: '-0.010' } })
    expect(change).toHaveBeenLastCalledWith('-0.010')
    fireEvent.blur(input)
    expect(blur).toHaveBeenCalledOnce()
    expect(screen.getByText('HKD')).toBeInTheDocument()
  })

  it('shows the currency suffix without an embedded currency picker', () => {
    render(
      <CurrencyAmountInput
        id="budget-total"
        currency="hkd"
        amount="20000"
        amountAriaLabel="Monthly budget (HKD)"
        onAmountChange={vi.fn()}
      />
    )

    expect(screen.getByRole('textbox', { name: 'Monthly budget (HKD)' })).toBeInTheDocument()
    expect(screen.getByText('HKD')).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
  })
  it('shows direction separately while preserving the positive amount and change callback', () => {
    const change = vi.fn()
    const { container, rerender } = render(
      <CurrencyAmountInput
        id="transaction"
        currency="HKD"
        amount="123.45"
        sign="−"
        onAmountChange={change}
      />
    )
    expect(container.querySelector('[data-amount-sign]')).toHaveTextContent('−')
    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveValue('123.45')
    fireEvent.change(screen.getByRole('textbox', { name: 'Amount' }), { target: { value: '200' } })
    expect(change).toHaveBeenLastCalledWith('200')
    rerender(
      <CurrencyAmountInput
        id="transaction"
        currency="HKD"
        amount="123.45"
        sign="+"
        onAmountChange={change}
      />
    )
    expect(container.querySelector('[data-amount-sign]')).toHaveTextContent('+')
    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveValue('123.45')
  })
  it('preserves signed raw precision, the native ref, and blur callbacks with animated digits', () => {
    const ref = createRef<HTMLInputElement>()
    const change = vi.fn()
    const blur = vi.fn()
    render(
      <CurrencyAmountInput
        id="balance"
        amount="-17914.84"
        currency="HKD"
        amountInputRef={ref}
        onAmountChange={change}
        onAmountBlur={blur}
      />
    )
    const input = screen.getByRole('textbox', { name: 'Amount' })
    expect(ref.current).toBe(input)
    expect(input).toHaveValue('-17914.84')
    fireEvent.change(input, { target: { value: '-120.005' } })
    expect(change).toHaveBeenLastCalledWith('-120.005')
    fireEvent.blur(input)
    expect(blur).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Clear amount' }))
    expect(change).toHaveBeenLastCalledWith('')
  })
})
