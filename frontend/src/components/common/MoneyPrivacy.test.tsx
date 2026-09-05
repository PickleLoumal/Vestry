import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { MoneyParts } from './MoneyParts'

describe('MoneyParts privacy typography', () => {
  it('morphs all digits before compacting, preserving public minor-unit typography', () => {
    const { container, rerender } = render(
      <MoneyParts
        amount={34751.28}
        currency="HKD"
        options={{ minimumFractionDigits: 2 }}
        privacyMode="public"
      />
    )
    expect(screen.getByLabelText('34,751.28 HKD')).toBeInTheDocument()
    const dots = container.querySelectorAll('[data-privacy-digit]')
    expect(dots).toHaveLength(7)
    expect(dots[5].className).toContain('0.78em')
    expect(container.querySelector('[class*="0.78em"]')).not.toBeNull()
    rerender(
      <MoneyParts
        amount={34751.28}
        currency="HKD"
        options={{ minimumFractionDigits: 2 }}
        privacyMode="private-wide"
      />
    )
    expect(screen.getByLabelText('Balance hidden')).toBeInTheDocument()
    const hiddenDots = container.querySelectorAll('[data-privacy-digit]')
    expect(hiddenDots).toHaveLength(7)
    for (const dot of hiddenDots) expect(dot.className).not.toContain('0.78em')
  })

  it.each([
    [-17914.84, 6],
    [0.28, 3],
    [2854256.78, 6],
  ])('compacts %s to at most six source-order dots', (amount, count) => {
    const { container } = render(
      <MoneyParts
        amount={amount}
        currency="HKD"
        options={{ minimumFractionDigits: 2 }}
        privacyMode="private-compact"
      />
    )
    expect(container.querySelectorAll('[data-privacy-digit]')).toHaveLength(count)
    expect(container.querySelector('[class*="0.78em"]')).toBeNull()
    expect(screen.getByLabelText('Balance hidden')).toBeInTheDocument()
  })
})
