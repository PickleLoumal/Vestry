import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { CreditCardRepaymentDialog } from './CreditCardRepaymentDialog'

function setup(currency = 'HKD', overview = false) {
  const preview = vi.fn().mockResolvedValue({
    payment_amount: '800.00',
    funding_amount: '800.00',
    remaining_due: '777.77',
    card_credit: '0.00',
    snapshot_fingerprint: 'server-snapshot',
  })
  const submit = vi.fn().mockResolvedValue({ remainingAmount: 678 })
  render(
    <MemoryRouter>
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <CreditCardRepaymentDialog
          open
          cardAccount={{
            id: 'card',
            name: 'Visa Gold',
            type: 'credit_card',
            currency_code: 'HKD',
            current_balance: -1000,
          }}
          fundingAccounts={[
            {
              id: 'cash',
              name: 'Cash account',
              type: 'asset',
              currency_code: currency,
              current_balance: 5000,
            },
          ]}
          defaultFundingAccountId="cash"
          cycleStartDate="2026-08-14"
          closingDate="2026-09-14"
          dueDate="2026-10-08"
          paymentDate="2026-09-28"
          minimumAmount={100}
          minimumAvailable
          remainingAmount={1000}
          remainingAvailable
          onOpenChange={vi.fn()}
          onPreview={preview}
          onSubmit={submit}
        />
      </QueryClientProvider>
    </MemoryRouter>
  )
  if (!overview) fireEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
  return { preview, submit }
}
describe('server-owned statement payment', () => {
  it('restores the dated overview and Back transition without recording a payment', async () => {
    const { preview, submit } = setup('HKD', true)
    expect(
      screen.getByLabelText('Statement 2026-08-14 to 2026-09-14. Payment due 2026-10-08.')
    ).toBeInTheDocument()
    expect(screen.getByText('Aug 14 – Sep 14')).toBeInTheDocument()
    expect(screen.getByText('Payment window')).toBeInTheDocument()
    expect(screen.getByText('In 10 days')).toHaveAttribute('title', '2026-10-08')
    fireEvent.click(screen.getByRole('button', { name: 'Make a payment' }))
    expect(await screen.findByLabelText('Payment amount in HKD')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('button', { name: 'Make a payment' })).toBeInTheDocument()
    expect(preview).not.toHaveBeenCalled()
    expect(submit).not.toHaveBeenCalled()
  })

  it('records the exact preview and selected payment date with one submission', async () => {
    const { preview, submit } = setup()
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '800' } })
    fireEvent.click(screen.getByRole('button', { name: 'Payment date' }))
    fireEvent.click(screen.getByRole('button', { name: /Saturday, September 26th, 2026/ }))
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Record payment' })))
    expect(preview).toHaveBeenCalledWith({
      mode: 'custom',
      paymentAmount: '800',
      fundingAccountId: 'cash',
      fundingAmount: null,
      paymentDate: '2026-09-26',
    })
    expect(submit).toHaveBeenCalledWith({
      mode: 'custom',
      paymentAmount: '800.00',
      fundingAmount: '800.00',
      fundingAccountId: 'cash',
      paymentDate: '2026-09-26',
      snapshotFingerprint: 'server-snapshot',
    })
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
    expect(
      screen.getByText('Remaining balance', { selector: 'dt' }).nextElementSibling
    ).toHaveTextContent('678')
    expect(screen.queryByRole('button', { name: 'Review payment' })).not.toBeInTheDocument()
  })
  it('preserves actual sent and received money across currencies', async () => {
    const { preview, submit } = setup('USD')
    expect(screen.getByLabelText('Account debit in USD')).toHaveValue('')
    fireEvent.change(screen.getByLabelText('Account debit in USD'), { target: { value: '17.25' } })
    preview.mockResolvedValue({
      payment_amount: '1000.00',
      funding_amount: '17.25',
      remaining_due: '0.00',
      card_credit: '0.00',
      snapshot_fingerprint: 'fx-snapshot',
    })
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Record payment' })))
    expect(submit).toHaveBeenCalledWith(
      expect.objectContaining({ fundingAmount: '17.25', paymentAmount: '1000.00' })
    )
  })
  it('keeps the input available after server precision rejection', async () => {
    const { preview, submit } = setup()
    preview.mockRejectedValue(new Error('HKD supports 2 minor units'))
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '1.001' } })
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Record payment' })))
    expect(await screen.findByRole('alert')).toHaveTextContent('HKD supports 2 minor units')
    expect(submit).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeEnabled()
    expect(screen.getByLabelText('Payment amount in HKD')).toHaveValue('1.001')
  })
  it('records once on repeated clicks and reports success after persistence', async () => {
    const { submit } = setup()
    let finish!: (value: { remainingAmount: number }) => void
    submit.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve
        })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
    expect(submit).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument()
    await act(async () => finish({ remainingAmount: 200 }))
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
  })
})
