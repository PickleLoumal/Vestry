import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import type { AccountResponse } from '@/shared/api'
import { ApiError } from '@/shared/api/fetcher'
import { updateAccountAccountsAccountIdPut as updateAccount } from '@/shared/api/generated/endpoints/accounts/accounts'
import { AccountCardInformation } from './AccountDetailsSidebar'

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', async (original) => ({
  ...(await original<object>()),
  updateAccountAccountsAccountIdPut: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))
vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: vi.fn(),
}))

vi.mock('@/components/ui/VestryDatePicker', () => ({
  VestryDatePicker: ({
    ariaLabel,
    value,
    onChange,
  }: {
    ariaLabel: string
    value: string
    onChange: (value: string) => void
  }) => (
    <input
      type="date"
      aria-label={ariaLabel}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}))
const account: AccountResponse = {
  id: 'card',
  name: 'Visa Gold',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: 0,
  include_net_worth: true,
  card_network: 'visa',
}
function show(value = account) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <AccountCardInformation account={value} />
    </QueryClientProvider>
  )
  return client
}
beforeEach(() => {
  vi.mocked(updateAccount)
    .mockReset()
    .mockResolvedValue({ success: true, account, message: 'Saved' })
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: true,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
})
it('edits the name without sending other properties and refreshes the account list', async () => {
  const client = show()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  fireEvent.click(screen.getByRole('button', { name: 'Edit account' }))
  fireEvent.change(screen.getByLabelText('Account name'), {
    target: { value: '  Travel card  ' },
  })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  fireEvent.keyDown(screen.getByLabelText('Account name'), { key: 'Enter' })
  await waitFor(() => expect(updateAccount).toHaveBeenCalledWith('card', { name: 'Travel card' }))
  await waitFor(() => expect(invalidate).toHaveBeenCalled())
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})
it('cancels an unsubmitted name with Escape', () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: 'Edit account' }))
  fireEvent.change(screen.getByLabelText('Account name'), {
    target: { value: 'Draft' },
  })
  fireEvent.keyDown(screen.getByLabelText('Account name'), { key: 'Escape' })
  expect(updateAccount).not.toHaveBeenCalled()
  expect(screen.getByText('Visa Gold')).toBeInTheDocument()
})
it('saves network and retains an edit entry for the default network', async () => {
  show({ ...account, card_network: 'generic' })
  fireEvent.click(screen.getByRole('button', { name: 'Edit network' }))
  fireEvent.click(screen.getByRole('button', { name: 'Mastercard' }))
  await waitFor(() =>
    expect(updateAccount).toHaveBeenCalledWith('card', {
      card_network: 'mastercard',
    })
  )
})
it('uses the existing currency search and submits only the currency', async () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: 'Edit currency' }))
  fireEvent.change(screen.getByLabelText('Search currency'), {
    target: { value: 'USD' },
  })
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /USD/ }))
  await waitFor(() =>
    expect(updateAccount).toHaveBeenCalledWith('card', {
      currency_code: 'USD',
    })
  )
})
it('keeps the original type and surfaces the backend financial-history guard', async () => {
  vi.mocked(updateAccount).mockRejectedValue(
    new ApiError(400, 'Invalid account change', {
      detail: 'Account currency and type cannot change after financial history exists',
    })
  )
  show()
  fireEvent.click(screen.getByRole('button', { name: 'Edit type' }))
  fireEvent.click(screen.getByRole('button', { name: 'Asset' }))
  await waitFor(() =>
    expect(toast.error).toHaveBeenCalledWith(
      'Account currency and type cannot change after financial history exists'
    )
  )
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Edit type' })).toHaveTextContent('Credit card')
  expect(updateAccount).toHaveBeenCalledWith('card', { account_type: 'asset' })
})
it('collects the required date pair when converting an account to a credit card', async () => {
  show({ ...account, type: 'asset' })
  fireEvent.click(screen.getByRole('button', { name: 'Edit type' }))
  fireEvent.click(screen.getByRole('button', { name: 'Credit card' }))
  expect(updateAccount).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('Statement date'), {
    target: { value: '2026-10-14' },
  })
  fireEvent.change(screen.getByLabelText('Payment due date'), {
    target: { value: '2026-11-08' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() =>
    expect(updateAccount).toHaveBeenCalledWith('card', {
      account_type: 'credit_card',
      credit_card: { closing_date: '2026-10-14', due_date: '2026-11-08' },
    })
  )
})

it('saves a name on blur and preserves a rejected draft for retry', async () => {
  vi.mocked(updateAccount).mockRejectedValueOnce(
    new ApiError(400, 'Name conflict', {
      detail: 'Account name already exists',
    })
  )
  show()
  fireEvent.click(screen.getByRole('button', { name: 'Edit account' }))
  fireEvent.change(screen.getByLabelText('Account name'), {
    target: { value: 'Travel' },
  })
  fireEvent.blur(screen.getByLabelText('Account name'))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Account name already exists'))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Account name')).toHaveValue('Travel')
  expect(updateAccount).toHaveBeenCalledTimes(1)
})

it('does not submit Enter while composing a name', () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: 'Edit account' }))
  fireEvent.change(screen.getByLabelText('Account name'), {
    target: { value: '旅行卡' },
  })
  fireEvent.keyDown(screen.getByLabelText('Account name'), {
    key: 'Enter',
    isComposing: true,
  })
  expect(updateAccount).not.toHaveBeenCalled()
  expect(screen.getByLabelText('Account name')).toHaveFocus()
  fireEvent.keyDown(screen.getByLabelText('Account name'), { key: 'Escape' })
})

it('edits credit limit inline and saves only the exact amount, without cycle fields', async () => {
  show({ ...account, credit_card: { credit_limit: 4000 } })
  fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Credit limit')).toHaveValue('4,000.00')
  fireEvent.change(screen.getByLabelText('Credit limit'), {
    target: { value: '5,000.25' },
  })
  fireEvent.keyDown(screen.getByLabelText('Credit limit'), { key: 'Enter' })
  await waitFor(() =>
    expect(updateAccount).toHaveBeenCalledWith('card', {
      credit_card: { credit_limit: '5000.25' },
    })
  )
  expect(updateAccount).toHaveBeenCalledTimes(1)
})

it('cancels a credit limit edit without saving', () => {
  show({ ...account, credit_card: { credit_limit: 4000 } })
  fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
  fireEvent.change(screen.getByLabelText('Credit limit'), {
    target: { value: '5000' },
  })
  fireEvent.keyDown(screen.getByLabelText('Credit limit'), { key: 'Escape' })
  expect(updateAccount).not.toHaveBeenCalled()
  expect(screen.queryByLabelText('Credit limit')).not.toBeInTheDocument()
})

it.each(['-1', '4000.123', 'invalid'])(
  'rejects invalid credit limit %s using Sonner',
  async (value) => {
    show({ ...account, credit_card: { credit_limit: 4000 } })
    fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
    fireEvent.change(screen.getByLabelText('Credit limit'), {
      target: { value },
    })
    fireEvent.blur(screen.getByLabelText('Credit limit'))
    expect(toast.error).toHaveBeenCalledWith(
      'Enter a non-negative credit limit with at most 2 decimal places.'
    )
    expect(updateAccount).not.toHaveBeenCalled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  }
)

it('keeps a credit limit draft and uses Sonner if saving on blur fails', async () => {
  vi.mocked(updateAccount).mockRejectedValueOnce(
    new ApiError(400, 'Cannot save', {
      detail: 'Could not update credit limit',
    })
  )
  show({ ...account, credit_card: { credit_limit: 4000 } })
  fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
  fireEvent.change(screen.getByLabelText('Credit limit'), {
    target: { value: '5000' },
  })
  fireEvent.blur(screen.getByLabelText('Credit limit'))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not update credit limit'))
  expect(screen.getByLabelText('Credit limit')).toHaveValue('5,000')
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('groups the credit limit while typing without moving the caret to the end', () => {
  show({ ...account, credit_card: { credit_limit: 4000 } })
  fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
  const input = screen.getByLabelText('Credit limit') as HTMLInputElement
  fireEvent.change(input, {
    target: { value: '12000.00', selectionStart: 2, selectionEnd: 2 },
  })
  expect(input).toHaveValue('12,000.00')
  expect(input.selectionStart).toBe(2)
  fireEvent.change(input, { target: { value: '1234567.' } })
  expect(input).toHaveValue('1,234,567.')
  fireEvent.change(input, { target: { value: '1234567.0' } })
  expect(input).toHaveValue('1,234,567.0')
  fireEvent.change(input, { target: { value: '' } })
  expect(input).toHaveValue('')
})

it('lets deletion cross a generated separator', () => {
  show({ ...account, credit_card: { credit_limit: 4000 } })
  fireEvent.click(screen.getByRole('button', { name: 'Edit credit limit' }))
  const input = screen.getByLabelText('Credit limit') as HTMLInputElement
  input.setSelectionRange(2, 2)
  fireEvent.keyDown(input, { key: 'Backspace' })
  expect([input.selectionStart, input.selectionEnd]).toEqual([0, 2])
  input.setSelectionRange(1, 1)
  fireEvent.keyDown(input, { key: 'Delete' })
  expect([input.selectionStart, input.selectionEnd]).toEqual([1, 3])
})
