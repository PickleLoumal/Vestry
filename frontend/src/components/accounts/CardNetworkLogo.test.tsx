import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CardNetworkLogo } from './CardNetworkLogo'

describe('CardNetworkLogo', () => {
  it.each(['visa', 'mastercard', 'amex', 'unionpay', 'jcb'] as const)(
    'renders %s in mono without changing brand-mode artwork',
    (network) => {
      const { container, rerender } = render(
        <CardNetworkLogo network={network} surface="dark" tone="mono" />
      )
      const logo = container.querySelector('img')!
      const src = logo.getAttribute('src')
      expect(logo).toHaveClass('grayscale')
      expect(logo).toHaveAttribute('data-card-logo-tone', 'mono')
      rerender(<CardNetworkLogo network={network} surface="dark" />)
      expect(container.querySelector('img')).not.toHaveClass('grayscale')
      expect(container.querySelector('img')).toHaveAttribute('src', src)
    }
  )
  it('keeps Visa blue on light surfaces', () => {
    const { container } = render(<CardNetworkLogo network="visa" surface="light" />)

    const logo = container.querySelector('img')
    expect(logo).not.toBeNull()
    expect(logo).not.toHaveClass('brightness-0')
    expect(logo).not.toHaveClass('invert')
  })

  it('renders Visa as white on dark card surfaces', () => {
    const { container } = render(<CardNetworkLogo network="visa" surface="dark" />)

    const logo = container.querySelector('img')
    expect(logo).not.toBeNull()
    expect(logo).toHaveClass('brightness-0')
    expect(logo).toHaveClass('invert')
  })

  it('uses the shared official Amex artwork', () => {
    const { container } = render(<CardNetworkLogo network="amex" surface="light" />)

    const logo = container.querySelector('img')
    expect(logo).not.toBeNull()
    expect(logo).toHaveAttribute('data-card-network', 'amex')
    expect(logo?.getAttribute('src')).toContain("viewBox='0%200%2070%2070'")
    expect(logo?.getAttribute('src')).toContain("fill='%230071CE'")
  })

  it('renders UnionPay network artwork', () => {
    const { container } = render(<CardNetworkLogo network="unionpay" surface="dark" />)

    const logo = container.querySelector('img')
    expect(logo).not.toBeNull()
    expect(logo).toHaveAttribute('data-card-network', 'unionpay')
    expect(logo).toHaveAttribute('data-card-logo-tone', 'brand')
  })

  it('keeps the UnionPay monochrome artwork available as a silver tone', () => {
    const { container } = render(<CardNetworkLogo network="unionpay" tone="silver" />)

    const logo = container.querySelector('img')
    expect(logo).not.toBeNull()
    expect(logo).toHaveAttribute('data-card-network', 'unionpay')
    expect(logo).toHaveAttribute('data-card-logo-tone', 'silver')
  })
})
