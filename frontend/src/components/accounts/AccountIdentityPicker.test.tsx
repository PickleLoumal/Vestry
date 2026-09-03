import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { AccountIdentityPicker } from './AccountIdentityPicker'

vi.mock('@/components/accounts/accountPreviewApi', () => ({
  useAccountPreview: () => ({
    data: {
      account: {
        id: 'account-1',
        name: 'Operating account',
        type: 'asset',
        currency_code: 'CNY',
        current_balance: 1250,
        include_net_worth: true,
        card_network: 'generic',
      },
      recent_transactions: [],
    },
    isError: false,
    isFetching: false,
  }),
}))

describe('AccountIdentityPicker', () => {
  it('opens the shared L2 account preview when an L1 row is hovered', async () => {
    const user = userEvent.setup()

    render(
      <AccountIdentityPicker
        id="dedicated-account"
        label="Dedicated account"
        value=""
        accounts={[
          {
            id: 'account-1',
            name: 'Operating account',
            type: 'asset',
            currency_code: 'CNY',
            current_balance: 1250,
            card_network: 'generic',
          },
        ]}
        onValueChange={vi.fn()}
        contentClassName="w-[var(--radix-popover-trigger-width)] min-w-0"
      />
    )

    await user.click(screen.getByRole('combobox', { name: 'Dedicated account' }))
    await user.hover(screen.getByText('Operating account'))

    expect(screen.getByLabelText('Operating account preview')).toBeInTheDocument()
    expect(screen.getByText('No recent transactions')).toBeInTheDocument()
    const menu = document.querySelector('[data-radix-popper-content-wrapper]')?.firstElementChild
    expect(menu).toHaveClass('w-[var(--radix-popover-trigger-width)]', 'min-w-0')
    expect(menu).not.toHaveClass('w-[210px]')
  })
})
