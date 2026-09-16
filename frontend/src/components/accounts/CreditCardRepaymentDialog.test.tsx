import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import {
  CreditCardRepaymentDialog,
  type CreditCardRepaymentResult,
  formatDueDistance,
} from './CreditCardRepaymentDialog'

function renderPayment({
  sourceCurrency = 'HKD',
  minimumAmount = 100,
  defaultFundingAccountId = 'cash',
} = {}) {
  const onSubmit = vi.fn<(draft: unknown) => Promise<CreditCardRepaymentResult | null>>()
  const onOpenChange = vi.fn()
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <CreditCardRepaymentDialog
        open
        cardAccount={{
          id: 'card',
          name: 'Visa Gold',
          type: 'liability',
          currency_code: 'HKD',
          current_balance: -1500,
        }}
        fundingAccounts={[
          {
            id: 'cash',
            name: 'Cash account',
            type: 'asset',
            currency_code: sourceCurrency,
            current_balance: 5000,
          },
        ]}
        defaultFundingAccountId={defaultFundingAccountId}
        cycleStartDate="2026-07-14"
        closingDate="2026-08-14"
        dueDate="2026-09-08"
        paymentDate="2026-09-05"
        minimumAmount={minimumAmount}
        remainingAmount={1000}
        onOpenChange={onOpenChange}
        onSubmit={onSubmit}
      />
    </QueryClientProvider>
  )
  fireEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
  return { onSubmit, onOpenChange }
}

describe('statement payment flow', () => {
  it('submits the selected balance correction without changing it to carry', async () => {
    const { onSubmit } = renderPayment()
    onSubmit.mockResolvedValue({ remainingAmount: 0 })
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '800' } })
    fireEvent.click(screen.getByRole('button', { name: 'Carry to next statement' }))
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Submit payment' })))
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        paymentAmount: 800,
        fundingAmount: 800,
        decision: 'reconcile',
      })
    )
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
  })

  it('marks missing required fields without adding an alert or advancing to submission', () => {
    const { onSubmit } = renderPayment({ defaultFundingAccountId: '' })
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(screen.getByRole('button', { name: 'Pay from: Choose an account' })).toHaveAttribute(
      'aria-invalid',
      'true'
    )
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Submit payment' })).not.toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '100' } })
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveAttribute('aria-invalid', 'false')
    expect(screen.getByRole('button', { name: 'Pay from: Choose an account' })).toHaveAttribute(
      'aria-invalid',
      'true'
    )
  })

  it('requires review, blocks duplicate submits, and only completes after the ledger accepts payment', async () => {
    const { onSubmit, onOpenChange } = renderPayment()
    let resolve!: (result: CreditCardRepaymentResult) => void
    onSubmit.mockImplementation(
      () =>
        new Promise((result) => {
          resolve = result
        })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(onSubmit).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Submit payment' }))
    expect(screen.getByRole('button', { name: 'Recording…' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Recording…' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument()
    expect(onSubmit).toHaveBeenCalledWith({
      mode: 'minimum',
      paymentAmount: 100,
      fundingAccountId: 'cash',
      fundingAmount: 100,
      decision: 'carry',
    })
    await act(async () => resolve({ remainingAmount: 678 }))
    await waitFor(
      () =>
        expect(
          screen.getByText('Remaining balance', { selector: 'dt' }).nextElementSibling
        ).toHaveTextContent('678'),
      { timeout: 3000 }
    )
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('preserves the actual FX debit when returning from review and stays on review after failure', async () => {
    const { onSubmit } = renderPayment({ sourceCurrency: 'USD' })
    fireEvent.change(screen.getByLabelText('Account debit in USD'), { target: { value: '17.25' } })
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByLabelText('Account debit in USD')).toHaveValue('17.25')
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    onSubmit
      .mockRejectedValueOnce(new Error('Payment rejected'))
      .mockResolvedValueOnce({ remainingAmount: 900 })
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Submit payment' })))
    expect(screen.getByRole('alert')).toHaveTextContent('Payment rejected')
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument()
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ paymentAmount: 100, fundingAmount: 17.25 })
    )
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Submit payment' })))
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
  })

  it('uses the remaining balance when minimum is satisfied and validates custom amount precision', () => {
    const { onSubmit } = renderPayment({ minimumAmount: 0 })
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('1000.00')
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), {
      target: { value: '1050.001' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), {
      target: { value: '1050.00' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Review' }))
    expect(screen.getByText('Difference', { selector: 'dt' }).nextElementSibling).toHaveTextContent(
      'Leave card credit'
    )
  })
})

describe('formatDueDistance', () => {
  const today = new Date(2026, 6, 19)

  it.each([
    ['2026-07-19', 'Today'],
    ['2026-07-20', 'Tomorrow'],
    ['2026-07-24', 'In 5 days'],
    ['2026-08-09', 'In 3 weeks'],
    ['2026-07-18', 'Overdue by 1 day'],
    ['2026-07-08', 'Overdue by 11 days'],
    ['2026-06-28', 'Overdue by 3 weeks'],
  ])('formats %s as %s', (dueDate, expected) => {
    expect(formatDueDistance(dueDate, today)).toBe(expected)
  })

  it('falls back when the due date is invalid', () => {
    expect(formatDueDistance('2026-02-30', today)).toBe('Date unavailable')
  })
})
