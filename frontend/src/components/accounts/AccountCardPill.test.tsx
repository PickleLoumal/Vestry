import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AccountCardPill, formatAccountCardPillLabel } from './AccountCardPill'

describe('AccountCardPill', () => {
  it('renders a network logo with a masked last-four label', () => {
    const { container } = render(
      <AccountCardPill value="HSBC One" cardLast4="3197" network="unionpay" />
    )

    expect(container.querySelector('[data-card-network="unionpay"]')).not.toBeNull()
    expect(container.querySelector('[data-card-logo-tone="silver"]')).not.toBeNull()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
  })

  it('renders an account variant with logo, card name, and last four', () => {
    const { container } = render(
      <AccountCardPill
        variant="account"
        value="HSBC Visa Gold Card"
        cardLast4="4821"
        network="visa"
      />
    )

    expect(container.querySelector('[data-card-network="visa"]')).not.toBeNull()
    expect(screen.getByText('HSBC Visa Gold Card')).toBeInTheDocument()
    expect(screen.getByText('•••• 4821')).toBeInTheDocument()
  })

  it('normalizes account labels that end with four digits', () => {
    expect(formatAccountCardPillLabel({ value: '汇丰One(3197)' })).toBe('•••• 3197')
  })

  it('falls back to plain text for non-card accounts by default', () => {
    const { container } = render(<AccountCardPill value="Cash Wallet" network="generic" />)

    expect(container.querySelector('.rounded-full')).toBeNull()
    expect(screen.getByText('Cash Wallet')).toBeInTheDocument()
  })
})
