import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CreateAccountMorphingForm } from './CreateAccountMorphingForm'
import { AccountForm } from './index'

vi.mock('@/components/ui/VestryDatePicker', () => ({
  VestryDatePicker: ({
    value,
    onChange,
    ariaLabel,
  }: { value: string; onChange: (value: string) => void; ariaLabel: string }) => (
    <input
      type="date"
      aria-label={ariaLabel}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}))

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
  it('requires both statement and payment dates before confirmation and submits them', async () => {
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
    expect(screen.getAllByText('Choose a date.')).toHaveLength(2)
    expect(onSubmit).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Statement date'), {
      target: { value: '2026-10-31' },
    })
    fireEvent.change(screen.getByLabelText('Payment due date'), { target: { value: '2026-11-15' } })
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Step 3 of 3: Confirm')).toBeInTheDocument()
    expect(screen.getByText('2026-10-31')).toBeInTheDocument()
    expect(screen.getByText('2026-11-15')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Save account/i }))
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        creditCard: expect.objectContaining({
          closing_date: '2026-10-31',
          due_date: '2026-11-15',
        }),
      })
    )
  })
  it.each([
    ['Yes', true],
    ['No', false],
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
            isLiquid: false,
          }}
          onSubmit={onSubmit}
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Cotton card face' }))
      expect(document.querySelector('[data-card-side="front"]')).toHaveAttribute(
        'data-card-art',
        'vestry:cotton'
      )
      const liquidity = screen.getByRole('switch', { name: 'Liquidity' })
      if (expected) await userEvent.click(liquidity)
      expect(liquidity).toHaveAttribute('aria-checked', String(expected))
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
          isLiquid: expected,
          cardArtId: 'vestry:cotton',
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
            closing_date: '2026-10-14',
            due_date: '2026-11-08',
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
    expect(screen.getByLabelText('Statement date')).toHaveValue('2026-10-14')
    expect(screen.getByLabelText('Payment due date')).toHaveValue('2026-11-08')
    expect(screen.queryByLabelText('Autopay')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Minimum payment rule')).not.toBeInTheDocument()
  })
})

it('saves a binary liquidity change from the existing-account editor', async () => {
  const onSubmit = vi.fn()
  render(
    <AccountForm
      account={{
        id: 'asset-1',
        name: 'Savings',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 100,
        is_liquid: true,
        include_net_worth: true,
        card_network: 'generic',
        card_last4: '1234',
      }}
      accounts={[]}
      onSubmit={onSubmit}
      onCancel={vi.fn()}
    />
  )
  const liquidity = screen.getByRole('switch', { name: 'Liquidity' })
  expect(liquidity).toHaveAttribute('aria-checked', 'true')
  await userEvent.click(liquidity)
  await userEvent.click(screen.getByRole('button', { name: /Save account/i }))
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ isLiquid: false }))
  expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('liquidityClass')
})
