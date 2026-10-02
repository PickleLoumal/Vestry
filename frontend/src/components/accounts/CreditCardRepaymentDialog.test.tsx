import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CreditCardRepaymentDialog } from './CreditCardRepaymentDialog'

function setup(currency = 'HKD') {
  const preview = vi.fn().mockResolvedValue({
    payment_amount: '800.00',
    funding_amount: '800.00',
    remaining_due: '777.77',
    card_credit: '0.00',
    snapshot_fingerprint: 'server-snapshot',
  })
  const submit = vi.fn().mockResolvedValue({ remainingAmount: 678 })
  render(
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
  )
  return { preview, submit }
}
async function review() {
  fireEvent.click(screen.getByRole('button', { name: 'Review payment', exact: true }))
  await screen.findByRole('button', { name: 'Record payment', exact: true })
}
describe('server-owned statement payment', () => {
  it('displays the server preview verbatim and submits its exact amount and snapshot', async () => {
    const { preview, submit } = setup()
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '800' } })
    await review()
    expect(preview).toHaveBeenCalledWith({
      mode: 'custom',
      paymentAmount: '800',
      fundingAccountId: 'cash',
      fundingAmount: null,
    })
    expect(
      screen.getByText('Remaining balance', { selector: 'dt' }).nextElementSibling
    ).toHaveTextContent('777.77')
    expect(screen.queryByText('Statement amount is wrong?')).not.toBeInTheDocument()
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Record payment' })))
    expect(submit).toHaveBeenCalledWith({
      mode: 'custom',
      paymentAmount: '800.00',
      fundingAmount: '800.00',
      fundingAccountId: 'cash',
      snapshotFingerprint: 'server-snapshot',
    })
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
    expect(
      screen.getByText('Remaining balance', { selector: 'dt' }).nextElementSibling
    ).toHaveTextContent('678')
  })
  it('does not guess FX debit and preserves the actual input when going back', async () => {
    const { preview } = setup('USD')
    expect(screen.getByLabelText('Account debit in USD')).toHaveValue('')
    fireEvent.change(screen.getByLabelText('Account debit in USD'), { target: { value: '17.25' } })
    preview.mockResolvedValue({
      payment_amount: '1000.00',
      funding_amount: '17.25',
      remaining_due: '0.00',
      card_credit: '0.00',
      snapshot_fingerprint: 'fx-snapshot',
    })
    await review()
    expect(preview).toHaveBeenCalledWith(expect.objectContaining({ fundingAmount: '17.25' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByLabelText('Account debit in USD')).toHaveValue('17.25')
  })
  it('shows server precision rejection without allowing submission', async () => {
    const { preview, submit } = setup()
    preview.mockRejectedValue(new Error('HKD supports 2 minor units'))
    fireEvent.change(screen.getByLabelText('Payment amount in HKD'), { target: { value: '1.001' } })
    fireEvent.click(screen.getByRole('button', { name: 'Review payment' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('HKD supports 2 minor units')
    expect(submit).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
  })
  it('blocks duplicate writes and only reports success after persistence', async () => {
    const { submit } = setup()
    let finish!: (value: { remainingAmount: number }) => void
    submit.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve
        })
    )
    await review()
    fireEvent.click(screen.getByRole('button', { name: 'Record payment' }))
    fireEvent.click(screen.getByRole('button', { name: 'Recording…' }))
    expect(submit).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument()
    await act(async () => finish({ remainingAmount: 200 }))
    expect(screen.getByRole('button', { name: 'Done' })).toBeEnabled()
  })
})
