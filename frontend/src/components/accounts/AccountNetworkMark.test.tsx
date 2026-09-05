import amex from '@/assets/accounts/amex-circle.svg'
import mastercard from '@/assets/accounts/mastercard-circle.svg'
import unionpay from '@/assets/accounts/unionpay-mark.svg'
import visa from '@/assets/accounts/visa-circle.svg'
import { CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AccountNetworkMark } from './AccountNetworkMark'
import { AccountVestrySelectionOption } from './AccountVestrySelectionOption'
import { VESTRY_ACCOUNT_PILL_ICON_SIZE, VestryAccountPill } from './VestryAccountPill'
import type { CardNetwork } from './cardNetwork'

describe('circular account network identity', () => {
  it.each([
    ['visa', visa],
    ['mastercard', mastercard],
    ['amex', amex],
    ['unionpay', unionpay],
  ] as const)('uses the accepted %s artwork without a crop-frame wrapper', (network, src) => {
    const { container } = render(
      <AccountNetworkMark account={{ card_network: network }} iconSize={18} />
    )
    const logo = container.querySelector('img')
    expect(logo).toHaveAttribute('src', src)
    expect(logo).toHaveAttribute('data-account-network-avatar', '')
    expect(logo).toHaveStyle({ width: '18px', height: '18px' })
    expect(logo).toHaveClass('rounded-full', 'object-contain')
    expect(container.firstElementChild).toBe(logo)
    expect(logo).not.toHaveClass('invert', 'brightness-0')
    expect(container.querySelector('[data-card-network-frame]')).toBeNull()
  })

  it('centers the complete UnionPay mark with a proportional inset and gray fill', () => {
    const { container } = render(
      <AccountNetworkMark account={{ card_network: 'unionpay' }} iconSize={36} />
    )
    expect(container.querySelector('img')).toHaveStyle({
      width: '36px',
      height: '36px',
      padding: '6px',
      backgroundColor: '#E5E5E5',
      boxSizing: 'border-box',
    })
  })

  it('both pill variants and all sizes use the same avatar owner without changing identity text', () => {
    const networks: CardNetwork[] = ['visa', 'mastercard', 'amex', 'unionpay', 'jcb']
    for (const size of ['xs', 'sm', 'inline'] as const) {
      for (const variant of ['account', 'masked'] as const) {
        for (const network of networks) {
          const { container, unmount } = render(
            <VestryAccountPill
              network={network}
              value="My account"
              cardLast4="3197"
              size={size}
              variant={variant}
            />
          )
          const diameter = VESTRY_ACCOUNT_PILL_ICON_SIZE[size]
          const pill = container.querySelector('[data-slot="vestry-account-pill"]')
          const logo = container.querySelector('[data-account-network-avatar]')
          expect(logo?.parentElement).toBe(pill)
          expect(logo).toHaveStyle({ width: `${diameter}px`, height: `${diameter}px` })
          expect(pill).toHaveTextContent('•••• 3197')
          if (variant === 'account') expect(pill).toHaveTextContent('My account')
          unmount()
        }
      }
    }
  })

  it('selection options use the same brand avatar and generic accounts use a card fallback', () => {
    const { container, rerender } = render(
      <AccountVestrySelectionOption
        account={{ id: 'u', name: 'UnionPay', card_network: 'unionpay', card_last4: '3197' }}
        onSelect={() => {}}
      />
    )
    expect(container.querySelector('[data-account-network-avatar]')).toHaveAttribute(
      'src',
      unionpay
    )
    expect(container).toHaveTextContent('•••• 3197')
    rerender(<AccountNetworkMark account={{ name: 'Cash', card_network: 'generic' }} />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('svg')).not.toBeNull()
    const reference = render(<HugeiconsIcon icon={CreditCardIcon} size={15} strokeWidth={1.7} />)
    expect(container.querySelector('svg')?.innerHTML).toBe(
      reference.container.querySelector('svg')?.innerHTML
    )
  })
})
