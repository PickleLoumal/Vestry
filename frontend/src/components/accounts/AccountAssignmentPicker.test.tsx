import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { AccountAssignmentPicker } from './AccountAssignmentPicker'

describe('AccountAssignmentPicker', () => {
  it('keeps wheel events inside the scrollable account menu', async () => {
    const user = userEvent.setup()
    const bodyWheel = vi.fn()
    document.body.addEventListener('wheel', bodyWheel)

    render(
      <AccountAssignmentPicker
        label="HSBC Mastercard"
        ariaLabel="From account: HSBC Mastercard"
        filled
        accounts={Array.from({ length: 16 }, (_, index) => ({
          id: `account-${index}`,
          name: `Account ${index}`,
          currency_code: 'HKD',
          current_balance: index * 100,
        }))}
        onSelect={vi.fn()}
      />
    )

    await user.click(screen.getByRole('button', { name: 'From account: HSBC Mastercard' }))
    fireEvent.wheel(screen.getByRole('listbox'), { deltaY: 120 })

    expect(bodyWheel).not.toHaveBeenCalled()
    document.body.removeEventListener('wheel', bodyWheel)
  })
})
