import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AccountCardPill, formatAccountCardPillLabel } from './AccountCardPill'
import { VestryAccountPill } from './VestryAccountPill'

describe('AccountCardPill', () => {
  it('renders a network logo with a masked last-four label', () => {
    const { container } = render(
      <AccountCardPill value="HSBC Premier Mastercard" cardLast4="3197" network="mastercard" />
    )

    expect(container.querySelector('[data-card-network="mastercard"]')).not.toBeNull()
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

  it('keeps a compact card tail inside constrained account pills', () => {
    const { container } = render(
      <AccountCardPill
        variant="account"
        value="HSBC Visa Gold Card"
        cardLast4="4821"
        network="visa"
        compactLast4
      />
    )

    const pill = container.querySelector('[data-slot="vestry-account-pill"]')
    expect(pill).toHaveClass('max-w-full', 'overflow-hidden')
    expect(screen.getByText('HSBC Visa Gold Card')).toHaveClass('flex-1', 'truncate')
    expect(screen.getByText('4821')).toBeInTheDocument()
    expect(screen.queryByText('•••• 4821')).not.toBeInTheDocument()
  })

  it('uses a wallet icon for account pills without an issuer network', () => {
    const { container } = render(
      <AccountCardPill variant="account" value="京东白条" network="generic" />
    )

    const pill = container.querySelector('.rounded-full')
    expect(pill).not.toBeNull()
    expect(pill).toHaveClass('bg-white')
    const icon = pill?.querySelector('svg')
    expect(icon).not.toBeNull()
    expect(icon).toHaveAttribute('width', '14')
    expect(container.querySelector('[data-card-network]')).toBeNull()
    expect(screen.getByText('京东白条')).toBeInTheDocument()
  })

  it('uses a smaller wallet icon in xs account pills', () => {
    const { container } = render(
      <AccountCardPill variant="account" value="Cash" network="generic" size="xs" />
    )

    expect(container.querySelector('.rounded-full svg')).toHaveAttribute('width', '11')
  })

  it('owns the inline mention geometry in the Vestry account pill', () => {
    const { container } = render(
      <VestryAccountPill variant="account" value="Cash" network="generic" size="inline" />
    )

    const pill = container.querySelector('[data-slot="vestry-account-pill"]')
    expect(pill).toHaveStyle({
      height: 'auto',
      fontSize: '13px',
      lineHeight: `${(16 * 13) / 12}px`,
      fontWeight: '500',
      paddingInlineStart: `${(7 * 13) / 12}px`,
      paddingInlineEnd: `${(8 * 13) / 12}px`,
    })
    expect(pill?.querySelector('svg')).toHaveAttribute('width', '15')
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
