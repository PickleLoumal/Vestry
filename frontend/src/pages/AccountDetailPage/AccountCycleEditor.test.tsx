import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import type { AccountResponse } from '@/shared/api'
import { ApiError } from '@/shared/api/fetcher'
import { updateCreditCardCurrentCycleAccountsAccountIdCurrentCyclePatch as saveCycle } from '@/shared/api/generated/endpoints/accounts/accounts'
import { AccountCycleEditor } from './AccountCycleEditor'

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', async (original) => ({
  ...(await original<object>()),
  updateCreditCardCurrentCycleAccountsAccountIdCurrentCyclePatch: vi.fn(),
}))
vi.mock('@/components/transactions/api', () => ({ invalidateLedgerDerivedQueries: vi.fn() }))
vi.mock('@/components/ui/VestryDatePicker', () => ({
  VestryDatePicker: ({
    value,
    onChange,
    ariaLabel,
    disabled,
  }: {
    value: string
    onChange: (value: string) => void
    ariaLabel: string
    disabled: boolean
  }) => (
    <input
      type="date"
      value={value}
      aria-label={ariaLabel}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}))

const account: AccountResponse = {
  id: 'card',
  name: 'Card',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: 0,
  include_net_worth: true,
  card_network: 'visa',
  credit_card: {
    current_statement_date: '2026-10-19',
    current_payment_due_date: '2026-11-03',
  },
}
beforeEach(() => {
  vi.mocked(saveCycle).mockReset()
})

it('saves only the selected date together with the original revision and refreshes accounts', async () => {
  vi.mocked(saveCycle).mockResolvedValue([])
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(
    <QueryClientProvider client={client}>
      <AccountCycleEditor account={account} />
    </QueryClientProvider>
  )
  fireEvent.change(screen.getByLabelText('Edit statement date'), {
    target: { value: '2026-10-22' },
  })
  await waitFor(() =>
    expect(saveCycle).toHaveBeenCalledWith('card', {
      closing_date: '2026-10-22',
      due_date: '2026-11-03',
      expected_closing_date: '2026-10-19',
      expected_due_date: '2026-11-03',
    })
  )
  await waitFor(() => expect(invalidate).toHaveBeenCalled())
})

it('keeps confirmed dates and displays the server error when a save fails', async () => {
  vi.mocked(saveCycle).mockRejectedValue(
    new ApiError(400, 'Invalid cycle', {
      detail: 'The cycle has changed. Refresh and try again.',
    })
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AccountCycleEditor account={account} />
    </QueryClientProvider>
  )
  fireEvent.change(screen.getByLabelText('Edit payment due date'), {
    target: { value: '2026-11-09' },
  })
  expect(await screen.findByRole('alert')).toHaveTextContent('The cycle has changed')
  expect(screen.getByLabelText('Edit payment due date')).toHaveValue('2026-11-03')
})
