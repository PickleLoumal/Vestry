import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CreateAccountMorphingForm } from './CreateAccountMorphingForm'
import { AccountForm } from './index'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', ledger: null, isLoading: false, isError: false }),
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

beforeEach(() => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('CreateAccountMorphingForm step advance', () => {
  it('requires both credit-card cycle days before confirmation and submits them', async () => {
    const onSubmit = vi.fn()
    render(
      <CreateAccountMorphingForm
        accounts={[]}
        onSubmit={onSubmit}
        initialData={{
          name: 'HSBC Visa',
          accountType: 'credit_card',
          currencyCode: 'HKD',
          cardLast4: '1234',
        }}
      />
    )
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByLabelText('Statement day')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Payment due day')).toHaveAttribute('aria-invalid', 'true')
    expect(onSubmit).not.toHaveBeenCalled()
    await userEvent.type(screen.getByLabelText('Statement day'), '31')
    await userEvent.type(screen.getByLabelText('Payment due day'), '15')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Step 3 of 3: Confirm')).toBeInTheDocument()
    expect(screen.getByText('31')).toBeInTheDocument()
    expect(screen.getByText('15')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Save account/i }))
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        creditCard: expect.objectContaining({
          statement_day: 31,
          payment_due_day: 15,
        }),
      })
    )
  })
  it.each([
    ['Cash and deposits', 'cash'],
    ['Restricted funds', 'restricted'],
  ] as const)(
    'persists the explicit liquidity choice %s while renaming',
    async (label, expected) => {
      const onSubmit = vi.fn()
      render(
        <CreateAccountMorphingForm
          accounts={[]}
          initialData={{
            name: 'Cash',
            accountType: 'asset',
            currencyCode: 'HKD',
            openingBalance: 100,
            cardLast4: '1234',
            liquidityClass: 'restricted',
          }}
          onSubmit={onSubmit}
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Deep pine' }))
      expect(document.querySelector('[data-card-side="front"]')).toHaveAttribute(
        'data-card-color',
        'pine'
      )
      await userEvent.click(screen.getByRole('combobox', { name: 'Liquidity classification' }))
      await userEvent.click(screen.getByRole('button', { name: label, exact: false }))
      expect(screen.getByText(label)).toBeVisible()
      await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
      expect(screen.queryByRole('switch', { name: 'Liquidity' })).not.toBeInTheDocument()
      await userEvent.clear(screen.getByLabelText('Account name'))
      await userEvent.type(screen.getByLabelText('Account name'), 'Unlocked time deposit')
      await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
      await userEvent.click(screen.getByRole('button', { name: /Save account/i }))
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Unlocked time deposit',
          liquidityClass: expected,
          cardColor: 'pine',
        })
      )
    }
  )

  it('advances Card → Details → Confirm via Continue clicks', async () => {
    render(<AccountForm account={null} accounts={[]} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    await userEvent.type(screen.getByLabelText('Card number'), '1234')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByLabelText('Account name')).toBeInTheDocument()
    expect(screen.getByText('Step 2 of 3: Details')).toBeInTheDocument()
    expect(screen.queryByText('Unclassified')).not.toBeInTheDocument()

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

  it('uses the create-card flow with existing card data prefilled', async () => {
    render(
      <CreateAccountMorphingForm
        accounts={[]}
        initialData={{
          name: 'HSBC Visa',
          accountType: 'credit_card',
          currencyCode: 'HKD',
          openingBalance: 1500,
          cardNetwork: 'visa',
          cardLast4: '8888',
          creditCard: {
            credit_limit: 10000,
            statement_day: 14,
            payment_due_day: 8,
            autopay_mode: 'minimum_due',
            minimum_payment_rule: 'fixed_amount',
            minimum_payment_fixed_amount: 500,
          },
        }}
        onSubmit={vi.fn()}
      />
    )

    expect(screen.getByLabelText('Card number')).toHaveValue('8888')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByLabelText('Account name')).toHaveValue('HSBC Visa')
    expect(screen.getByLabelText('Current owed')).toHaveValue(1500)
    expect(screen.getByLabelText('Credit limit')).toHaveValue(10000)
    expect(screen.getByLabelText('Statement day')).toHaveValue(14)
    expect(screen.getByLabelText('Payment due day')).toHaveValue(8)
    expect(screen.getByLabelText('Fixed minimum payment amount')).toHaveValue(500)
  })
})
