import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { CurrencyAmountInput } from './CurrencyAmountInput'

describe('CurrencyAmountInput', () => {
  it('includes the fixed currency in the amount input accessible name', () => {
    render(
      <CurrencyAmountInput
        id="budget-total"
        currency="hkd"
        amount="20000"
        amountAriaLabel="Monthly budget"
        hideCurrencyPicker
        onAmountChange={vi.fn()}
        onCurrencyChange={vi.fn()}
      />
    )

    expect(screen.getByRole('textbox', { name: 'Monthly budget (HKD)' })).toBeInTheDocument()
  })
})
