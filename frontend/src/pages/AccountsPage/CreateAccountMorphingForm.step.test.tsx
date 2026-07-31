import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { AccountForm } from './index'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', ledger: null, isLoading: false, isError: false }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

describe('CreateAccountMorphingForm step advance', () => {
  it('advances Card → Details → Confirm via Continue clicks', async () => {
    render(<AccountForm account={null} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    await userEvent.type(screen.getByLabelText('Card number'), '1234')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Account name')).toBeInTheDocument()
    expect(screen.getByText('Step 2 of 3: Details')).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Account name'), 'HSBC')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByText('Step 3 of 3: Confirm')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Save account/i })).toBeInTheDocument()
  })

  it('advances on Enter from Card and Details when the step is valid', async () => {
    render(<AccountForm account={null} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    const cardNumber = screen.getByLabelText('Card number')
    await userEvent.type(cardNumber, '1234')
    fireEvent.submit(cardNumber.closest('form')!)
    expect(await screen.findByLabelText('Account name')).toBeInTheDocument()

    const name = screen.getByLabelText('Account name')
    await userEvent.type(name, 'HSBC')
    fireEvent.submit(name.closest('form')!)
    expect(await screen.findByText('Step 3 of 3: Confirm')).toBeInTheDocument()
  })

  it('stays on Card and shows an error when Continue with empty last4', async () => {
    render(<AccountForm account={null} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the last 4 digits')
    expect(screen.getByText('Step 1 of 3: Card')).toBeInTheDocument()
  })
})
