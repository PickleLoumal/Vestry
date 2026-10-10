import type { AccountResponse } from '@/shared/api'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { AccountCardDetailFace } from './AccountCardDetailFace'

const account: AccountResponse = {
  id: 'detail-motion-card',
  name: 'Visa Gold',
  type: 'credit_card',
  card_network: 'visa',
  card_last4: '7486',
  currency_code: 'HKD',
  current_balance: 0,
  include_net_worth: true,
}

describe('Account detail card interaction', () => {
  it('flips to the back and returns to the front using the shared card control', () => {
    render(
      <MemoryRouter>
        <AccountCardDetailFace account={account} />
      </MemoryRouter>
    )
    const front = screen.getByRole('button', { name: 'Show back of Visa Gold' })
    expect(front).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(front, { detail: 0 })
    const back = screen.getByRole('button', { name: 'Show front of Visa Gold' })
    expect(back).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(back, { detail: 0 })
    expect(screen.getByRole('button', { name: 'Show back of Visa Gold' })).toHaveAttribute(
      'aria-expanded', 'false'
    )
  })
})
