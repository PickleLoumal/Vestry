import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AccountCardPill, formatAccountCardPillLabel } from './AccountCardPill'
import { VestryAccountLast4, VestryAccountPill } from './VestryAccountPill'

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

  it('keeps list tail typography inside the composer font and compact text reset', () => {
    const { container } = render(
      <>
        <style>{`
          .vestry-compact-typography span {
            font-weight: 400;
            letter-spacing: 0;
            line-height: 1.5;
          }
        `}</style>
        <div
          data-testid="composer"
          className="vestry-compact-typography"
          style={{ fontFamily: 'Inter', fontFeatureSettings: 'normal' }}
        >
          <VestryAccountLast4 cardLast4="5588" />
        </div>
        <div data-testid="ledger" style={{ fontFamily: 'var(--font-sans)' }}>
          <VestryAccountPill variant="account" accountName="Visa Testing" cardLast4="5588" />
        </div>
      </>
    )
    const [composerTail, ledgerTail] = screen.getAllByText('•••• 5588')
    const composerStyle = getComputedStyle(composerTail)
    const ledgerStyle = getComputedStyle(ledgerTail)
    for (const property of [
      'fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing',
      'fontVariantNumeric', 'fontFeatureSettings',
    ] as const) {
      expect(composerStyle[property]).toBe(ledgerStyle[property])
    }
    expect(composerTail).toHaveStyle({
      fontFamily: 'var(--font-sans)',
      fontSize: '12px',
      lineHeight: '16px',
      letterSpacing: '0.025em',
      fontVariantNumeric: 'tabular-nums',
      fontFeatureSettings: '"lnum", "tnum"',
    })
    expect(container.querySelector('[data-testid="composer"] [data-slot="vestry-account-pill"]'))
      .toBeNull()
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
      <VestryAccountPill
        variant="account"
        value="Cash"
        network="generic"
        size="inline"
        cardLast4="7486"
      />
    )

    const pill = container.querySelector('[data-slot="vestry-account-pill"]')
    expect(pill).toHaveStyle({
      height: 'auto',
      fontSize: '13px',
      lineHeight: `${(16 * 13) / 12}px`,
      fontWeight: 'calc(500 + var(--vestry-font-weight-offset, 0))',
      paddingBlock: '4px',
      paddingInlineStart: `${(7 * 13) / 12}px`,
      paddingInlineEnd: `${(8 * 13) / 12}px`,
    })
    const zoom = Number((pill as HTMLElement).style.zoom)
    expect(zoom).toBeCloseTo(24 / (16 * (13 / 12) + 8 + 2))
    expect((16 * (13 / 12) + 8 + 2) * zoom).toBeCloseTo(24)
    expect(pill?.querySelector('svg')).toHaveAttribute('width', '15')
    expect(pill?.querySelector('[data-slot="account-mask-value"]')).toHaveClass(
      'inline-flex',
      'items-center',
      'leading-none',
      'ms-[0.2em]',
      'gap-[0.25em]'
    )
    expect(pill?.querySelector('[data-slot="account-last4"]')).toHaveClass('leading-none')
    const dots = pill?.querySelector('[data-slot="account-mask-dots"]')
    expect(dots).toHaveAttribute('viewBox', '0 0 31 20')
    expect(dots).toHaveAttribute('preserveAspectRatio', 'xMidYMid meet')
    expect(dots).toHaveStyle({ width: '1.55em', height: '1em' })
    expect(dots).toHaveAttribute('aria-hidden', 'true')
    expect(dots?.children).toHaveLength(4)
    Array.from(dots?.children ?? []).forEach((dot) => {
      expect(dot.tagName).toBe('circle')
      expect(dot).toHaveAttribute('cy', '10')
      expect(dot).toHaveAttribute('r', '2')
    })
    expect(pill?.querySelector('[data-slot="account-last4"]')?.textContent).toBe('7486')
    expect(pill).toHaveTextContent('•••• 7486')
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
