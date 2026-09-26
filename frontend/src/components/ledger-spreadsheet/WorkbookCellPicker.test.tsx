import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { WorkbookCellPicker } from './WorkbookCellPicker'
import { TRANSACTION_FIELDS } from '@/components/tool-permission/ToolPermissionCard/shared/fieldConfig'

const account = (id: string, name: string) => ({
  id,
  name,
  type: 'asset',
  currency_code: 'HKD',
  current_balance: 100,
  card_network: 'visa',
  card_last4: '1234',
})
const mocks = vi.hoisted(() => ({ accounts: vi.fn() }))
vi.mock('@/components/transactions/api', () => ({ useAccountsForType: mocks.accounts }))
vi.mock('@/components/accounts/accountPreviewApi', () => ({
  useAccountPreview: () => ({ data: undefined }),
}))
vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/components/transactions/useTransactionBusinessTags', async (original) => ({
  ...(await original<typeof import('@/components/transactions/useTransactionBusinessTags')>()),
  useTransactionBusinessTags: () => ({ data: { tags: [] } }),
}))
vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: () => ({
    data: {
      items: [
        { id: 'food', name: 'Food', full_path: 'Food', type: 'expense', depth: 0, is_leaf: false },
        {
          id: 'lunch',
          name: 'Lunch',
          full_path: 'Food / Lunch',
          type: 'expense',
          depth: 1,
          parent_id: 'food',
          is_leaf: true,
        },
        {
          id: 'salary',
          name: 'Salary',
          full_path: 'Salary',
          type: 'income',
          depth: 0,
          is_leaf: true,
        },
      ],
    },
  }),
}))

beforeEach(() => {
  mocks.accounts.mockReturnValue({
    data: {
      source_accounts: [account('visa', 'Visa Gold')],
      destination_accounts: [account('visa', 'Visa Gold'), account('bank', 'Checking')],
    },
  })
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockImplementation((media: string) => ({
      media,
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
    }))
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function open(key: string, values: Record<string, string> = {}) {
  const onChange = vi.fn()
  const field = TRANSACTION_FIELDS.find((field) => field.key === key)
  if (!field) throw new Error('Unknown field')
  render(
    <WorkbookCellPicker field={field} values={{ type: 'expense', ...values }} onChange={onChange} />
  )
  // All actual triggers must be visible before any menu is opened.
  const trigger = screen.queryByRole('combobox') ?? screen.getByRole('button')
  expect(trigger).toBeVisible()
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(trigger)
  return { onChange }
}

it('opens the actual transaction type menu and only changes the selected cell', () => {
  const { onChange } = open('type', {
    source_account_id: 'visa',
    category_id: 'lunch',
    tags: 'Daily Expenses',
  })
  fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
  expect(onChange).toHaveBeenCalledWith({ type: 'transfer' })
})

it('uses account identity rows and prevents selecting the source as destination', () => {
  const { onChange } = open('destination_account_id', {
    type: 'transfer',
    source_account_id: 'visa',
  })
  const source = screen.getByText('Visa Gold').closest('button')
  expect(source).toBeDisabled()
  expect(screen.getAllByText(/1234/)).toHaveLength(2)
  fireEvent.click(screen.getByText('Checking'))
  expect(mocks.accounts).toHaveBeenCalledWith('transfer')
  expect(onChange).toHaveBeenCalledWith({ destination_account_id: 'bank' })
})

it('uses the searchable category hierarchy and returns the selected ID', async () => {
  const { onChange } = open('category_id', { category_id: 'lunch' })
  expect(screen.queryByText('Salary')).not.toBeInTheDocument()
  fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), {
    target: { value: 'Lunch' },
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Food / Lunch' }))
  // Choosing the current category is a dismiss, not a redundant mutation.
  expect(onChange).not.toHaveBeenCalled()
})

it('selects a category by ID instead of its displayed name', async () => {
  const { onChange } = open('category_id')
  fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), {
    target: { value: 'Lunch' },
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Food / Lunch' }))
  expect(onChange).toHaveBeenCalledWith({ category_id: 'lunch' })
})

it('reuses currency search and returns the currency code', async () => {
  const { onChange } = open('currency', { currency: 'HKD' })
  const search = screen.getByPlaceholderText(/Search currenc/i)
  fireEvent.change(search, { target: { value: 'USD' } })
  fireEvent.click(await screen.findByRole('button', { name: 'USD' }))
  expect(onChange).toHaveBeenCalledWith({ currency: 'USD' })
})

it('reuses ledger tags without deleting unrelated existing tags', () => {
  const { onChange } = open('tags', { tags: 'Daily Expenses, vacation' })
  fireEvent.click(screen.getByRole('button', { name: 'Fixed' }))
  expect(onChange).toHaveBeenCalledWith({ tags: 'vacation, Fixed Expenses' })
})

it('keeps the custom date dialog mounted and dismisses it on cancel', async () => {
  const { onChange } = open('date', { date: '2026-09-22' })
  fireEvent.click(screen.getByRole('button', { name: 'Custom…' }))
  expect(await screen.findByRole('dialog')).toHaveTextContent('Set transaction date')
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(onChange).not.toHaveBeenCalled()
})

it('shows the same selector trigger in read-only cells without opening its menu', () => {
  render(
    <WorkbookCellPicker
      field={TRANSACTION_FIELDS[1]}
      values={{ type: 'expense' }}
      disabled
      onChange={vi.fn()}
    />
  )
  const trigger = screen.getByRole('button', { name: 'Type: Expense' })
  expect(trigger).toBeVisible()
  expect(trigger).toBeDisabled()
  fireEvent.click(trigger)
  expect(screen.queryByRole('button', { name: 'Transfer' })).not.toBeInTheDocument()
})
