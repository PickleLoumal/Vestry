import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CardNetworkLogo } from './CardNetworkLogo'

describe('CardNetworkLogo', () => {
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
