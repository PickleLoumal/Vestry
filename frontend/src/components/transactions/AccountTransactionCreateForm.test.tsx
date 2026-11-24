import { toastIcons } from '@/components/ui/toast-icons'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import type { CategoryRecord } from '@/features/categories/types'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const transactionApiMocks = vi.hoisted(() => ({
  useTransactionAccounts: vi.fn(),
  useBookkeepingSuggestions: vi.fn(),
  refetchSuggestions: vi.fn(),
  useCreateTransaction: vi.fn(),
  useUpdateTransaction: vi.fn(),
  undoCreatedTransaction: vi.fn(),
  undoUpdatedTransaction: vi.fn(),
  invalidateLedgerDerivedQueries: vi.fn(),
  mutateAsync: vi.fn(),
  updateMutateAsync: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  dismiss: vi.fn(),
  warning: vi.fn(),
  error: vi.fn(),
}))

vi.mock('./api', () => ({
  useTransactionAccounts: transactionApiMocks.useTransactionAccounts,
  useBookkeepingSuggestions: transactionApiMocks.useBookkeepingSuggestions,
  useCreateTransaction: transactionApiMocks.useCreateTransaction,
  useUpdateTransaction: transactionApiMocks.useUpdateTransaction,
  undoCreatedTransaction: transactionApiMocks.undoCreatedTransaction,
  undoUpdatedTransaction: transactionApiMocks.undoUpdatedTransaction,
  invalidateLedgerDerivedQueries: transactionApiMocks.invalidateLedgerDerivedQueries,
}))

vi.mock('./useTransactionBusinessTags', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./useTransactionBusinessTags')>()
  return {
    ...actual,
    useTransactionBusinessTags: businessTagsMocks.useTransactionBusinessTags,
  }
})

vi.mock('sonner', () => ({
  toast: toastMocks,
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({
    currency: 'HKD',
    ledger: null,
    isLoading: false,
    isError: false,
  }),
}))

vi.mock('@/components/ai-elements/shimmer', () => ({
  Shimmer: ({ children, className }: { children: string; className?: string }) => (
    <span className={`bg-clip-text ${className ?? ''}`}>{children}</span>
  ),
}))

import {
  AccountTransactionCreateForm,
  parseTransactionDateInput,
} from './AccountTransactionCreateForm'
import type { TransactionResponse } from './types'

const ACCOUNTS_DATA = {
  source_accounts: [
    {
      id: 'acc-hkd',
      name: 'HSBC Checking',
      type: 'asset',
      currency_code: 'HKD',
      card_network: 'visa',
      card_last4: '3197',
    },
    {
      id: 'acc-hkd-savings',
      name: 'HKD Savings',
      type: 'asset',
      currency_code: 'HKD',
      card_network: 'mastercard',
      card_last4: '4444',
    },
    {
      id: 'acc-cny-unionpay',
      name: 'CNY UnionPay',
      type: 'asset',
      currency_code: 'CNY',
      card_network: 'unionpay',
      card_last4: '1785',
    },
    {
      id: 'acc-usd',
      name: 'US Wallet',
      type: 'asset',
      currency_code: 'USD',
    },
  ],
  destination_accounts: [
    {
      id: 'acc-hkd',
      name: 'HSBC Checking',
      type: 'asset',
      currency_code: 'HKD',
    },
    {
      id: 'acc-hkd-savings',
      name: 'HKD Savings',
      type: 'asset',
      currency_code: 'HKD',
      card_network: 'mastercard',
      card_last4: '4444',
    },
    {
      id: 'acc-usd',
      name: 'US Wallet',
      type: 'asset',
      currency_code: 'USD',
    },
  ],
}

const CATEGORIES: CategoryRecord[] = [
  {
    id: 'cat-dining',
    name: 'Dining',
    type: 'expense',
    parent_id: null,
    full_path: 'Dining',
    depth: 0,
    is_leaf: false,
    is_budgetable: true,
    color: '#B45309',
  },
  {
    id: 'cat-coffee',
    name: 'Coffee',
    type: 'expense',
    parent_id: 'cat-dining',
    full_path: 'Dining / Coffee',
    depth: 1,
    is_leaf: true,
    is_budgetable: true,
    color: '#D97706',
  },
  {
    id: 'cat-work',
    name: 'Work',
    type: 'expense',
    parent_id: null,
    full_path: 'Work',
    depth: 0,
    is_leaf: false,
    is_budgetable: true,
    color: '#52525B',
  },
  {
    id: 'cat-work-coffee',
    name: 'Coffee',
    type: 'expense',
    parent_id: 'cat-work',
    full_path: 'Work / Coffee',
    depth: 1,
    is_leaf: true,
    is_budgetable: true,
    color: '#71717A',
  },
  {
    id: 'cat-salary',
    name: 'Salary',
    type: 'income',
    parent_id: null,
    full_path: 'Income / Salary',
    depth: 1,
    is_leaf: true,
    is_budgetable: true,
    color: '#166534',
  },
]

const EDIT_TRANSACTION: TransactionResponse = {
  id: 'tx-edit',
  type: 'expense',
  amount: 86.51,
  currency: 'USD',
  amount_base: 675,
  reporting_currency: 'HKD',
  original_amount: 86.51,
  original_currency: 'USD',
  settled_amount: 675,
  settled_currency: 'HKD',
  description: 'Client coffee',
  date: '2026-07-06',
  source_account: 'HSBC Checking',
  source_account_id: 'acc-hkd',
  destination_account: '',
  destination_account_id: null,
  category: 'Coffee',
  category_id: 'cat-coffee',
  category_name: 'Coffee',
  category_path: 'Dining / Coffee',
  tags: ['audit', 'Daily Expenses'],
  exclude_from_ei: true,
  entry_kind: 'subscription_charge',
}

const EDIT_TRANSFER_TRANSACTION: TransactionResponse = {
  ...EDIT_TRANSACTION,
  id: 'tx-transfer-edit',
  type: 'transfer',
  amount: 780,
  currency: 'HKD',
  amount_base: 780,
  reporting_currency: 'HKD',
  original_amount: 780,
  original_currency: 'HKD',
  settled_amount: 100,
  settled_currency: 'USD',
  description: 'Move to US wallet',
  source_account: 'HSBC Checking',
  source_account_id: 'acc-hkd',
  destination_account: 'US Wallet',
  destination_account_id: 'acc-usd',
  category: null,
  category_id: null,
  category_name: null,
  category_path: null,
  tags: [],
  entry_kind: 'transfer',
}

function renderForm(props: Partial<ComponentProps<typeof AccountTransactionCreateForm>> = {}) {
  const onCancel = vi.fn()
  const onCreated = vi.fn()
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <Dialog open>
          <DialogContent className="flex h-[min(480px,calc(100vh-2rem))] flex-col gap-0 overflow-hidden p-0">
            <AccountTransactionCreateForm
              categories={CATEGORIES}
              fxRates={[{ symbol: 'HKD=X', label: 'USD/HKD', price: 7.8 }]}
              onCancel={onCancel}
              onCreated={onCreated}
              {...props}
            />
          </DialogContent>
        </Dialog>
      </MemoryRouter>
    </QueryClientProvider>
  )
  return { onCancel, onCreated }
}

async function choosePickerOption(buttonName: RegExp, optionName: string) {
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: buttonName }))
  await user.click(await screen.findByText(optionName))
}

describe('AccountTransactionCreateForm', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    transactionApiMocks.refetchSuggestions.mockReset()
    transactionApiMocks.useTransactionAccounts.mockReturnValue({
      data: ACCOUNTS_DATA,
      isLoading: false,
    })
    transactionApiMocks.mutateAsync.mockResolvedValue({
      success: true,
      message: 'Transaction created successfully',
      transaction: { id: 'tx-created', journal_entry_id: 'journal-created' },
    })
    transactionApiMocks.undoCreatedTransaction.mockResolvedValue(undefined)
    transactionApiMocks.undoUpdatedTransaction.mockResolvedValue(undefined)
    transactionApiMocks.invalidateLedgerDerivedQueries.mockResolvedValue(undefined)
    transactionApiMocks.useCreateTransaction.mockReturnValue({
      mutateAsync: transactionApiMocks.mutateAsync,
      isPending: false,
    })
    transactionApiMocks.updateMutateAsync.mockResolvedValue({
      success: true,
      message: 'Transaction updated successfully',
    })
    transactionApiMocks.useUpdateTransaction.mockReturnValue({
      mutateAsync: transactionApiMocks.updateMutateAsync,
      isPending: false,
    })
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: undefined,
      isFetching: false,
    })
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: {
        tags: [{ tag: 'Daily Expenses', count: 3 }],
        total_transactions_with_business_tag: 3,
      },
    })
  })

  it('normalizes year-first and day-first custom date input formats', () => {
    for (const input of [
      '2026/07/06',
      '2026.07.06',
      '2026-07-06',
      '06/07/2026',
      '06.07.2026',
      '06-07-2026',
      '20260706',
      '06072026',
    ]) {
      const parsedDate = parseTransactionDateInput(input)
      expect(parsedDate && getLocalDateKey(parsedDate)).toBe('2026-07-06')
    }
    expect(parseTransactionDateInput('2026-02-31')).toBeUndefined()
    expect(parseTransactionDateInput('07-06-26')).toBeUndefined()
  })

  it('creates an expense with an explicitly chosen required ledger tag', async () => {
    const user = userEvent.setup()
    const { onCreated } = renderForm({
      initialCategoryId: 'cat-coffee',
      initialTag: 'all',
    })

    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    expect(
      screen.queryByText('Amount, description, and account are required.')
    ).not.toBeInTheDocument()
    expect(
      document.querySelector('[data-testid="transaction-create-form"] footer')
    ).not.toBeInTheDocument()
    const transactionForm = screen.getByTestId('transaction-create-form')
    expect(transactionForm.querySelector('header')).toHaveClass('px-5')
    expect(transactionForm.querySelector('header + div')).toHaveClass('px-5')
    expect(screen.getByRole('heading', { name: 'New transaction' })).toBeInTheDocument()
    const typePill = screen.getByRole('button', { name: 'Type: Expense' })
    expect(typePill.querySelectorAll('svg')).toHaveLength(1)
    expect(transactionForm.querySelector('header')).toContainElement(typePill)
    expect(screen.getByLabelText('Transaction details')).not.toContainElement(typePill)
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveClass('h-[26px]')
    expect(screen.getByLabelText('Transaction details')).toContainElement(
      screen.getByRole('combobox', { name: 'Currency' })
    )
    const detailsRow = screen.getByLabelText('Transaction details')
    const submitButton = screen.getByRole('button', { name: 'Add transaction' })
    expect(detailsRow).toContainElement(submitButton)
    expect(detailsRow).toHaveClass('flex-nowrap')
    expect(submitButton).toHaveClass('h-7', 'rounded-full')
    expect(submitButton.parentElement?.parentElement).toHaveClass('ml-auto')
    expect(typePill).toHaveClass('max-w-[min(10.5rem,100%)]')
    await user.click(typePill)
    expect(typePill).toHaveClass('max-w-none', 'min-w-max')
    expect(typePill).not.toHaveClass('max-w-[min(10.5rem,100%)]')
    await user.keyboard('{Escape}')
    const descriptionEditor = screen.getByRole('textbox', { name: 'Description' })
    expect(descriptionEditor.tagName).toBe('TEXTAREA')
    expect(descriptionEditor).toHaveClass(
      'min-h-16',
      'flex-1',
      'resize-none',
      'rounded-[16px]',
      'border-0',
      'bg-gradient-to-b',
      'from-surface-soft/80',
      'to-background'
    )
    expect(descriptionEditor).not.toHaveClass('h-16', 'shrink-0', 'min-h-24', 'border-zinc-200')
    expect(descriptionEditor.parentElement).toHaveClass('flex-1', 'flex-col')
    expect(screen.getByText('Quick suggestions')).toHaveClass('text-[13px]')
    expect(screen.getByTestId('vestry-intelligence-logo')).toHaveAttribute('data-matching', 'false')
    expect(screen.getByTestId('vestry-intelligence-logo').querySelector('svg')).toHaveClass(
      'text-subtle'
    )
    expect(screen.queryByText('Vestry Intelligence')).not.toBeInTheDocument()
    expect(screen.queryByText('Details')).not.toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '42.50')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Coffee with client')
    await choosePickerOption(/^Account:/, 'HSBC Checking')

    expect(document.querySelector('[data-card-thumbnail]')).not.toBeNull()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
    await choosePickerOption(/^Ledger tag:/, 'Daily')
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))

    await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
    const payload = transactionApiMocks.mutateAsync.mock.calls[0][0]
    expect(payload).toEqual({
      type: 'expense',
      amount: 42.5,
      currency: 'HKD',
      description: 'Coffee with client',
      date: getLocalDateKey(),
      source_account_id: 'acc-hkd',
      category_id: 'cat-coffee',
      tags: ['Daily Expenses'],
    })
    expect(payload).not.toHaveProperty('category_name')
    expect(onCreated).toHaveBeenCalledTimes(1)
    expect(toastMocks.success).toHaveBeenCalledWith('Transaction added', {
      icon: toastIcons.addTransaction,
      description: 'Coffee with client',
      action: expect.objectContaining({ props: expect.objectContaining({ children: 'View' }) }),
      cancel: expect.objectContaining({ props: expect.objectContaining({ children: 'Undo' }) }),
      duration: 5_000,
    })
    toastMocks.success.mock.calls.at(-1)?.[1].cancel.props.onClick()
    await waitFor(() =>
      expect(transactionApiMocks.undoCreatedTransaction).toHaveBeenCalledWith(
        'tx-created',
        'journal-created'
      )
    )
  })

  it('mirrors the description field into the composer breadcrumb title', async () => {
    const user = userEvent.setup()
    renderForm()

    expect(screen.getByRole('heading', { name: 'New transaction' })).toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Lunch with friends')

    expect(screen.getByRole('heading', { name: 'Lunch with friends' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'New transaction' })).not.toBeInTheDocument()

    await user.clear(screen.getByRole('textbox', { name: 'Description' }))
    expect(screen.getByRole('heading', { name: 'New transaction' })).toBeInTheDocument()
  })

  it('reuses the add form for editing and updates the prefilled transaction in place', async () => {
    const user = userEvent.setup()
    const { onCreated } = renderForm({ transaction: EDIT_TRANSACTION })

    const form = screen.getByTestId('transaction-edit-form')
    expect(form).toHaveAttribute('data-mode', 'edit')
    expect(screen.getByRole('heading', { name: 'Client coffee' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveValue('86.51')
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('Client coffee')
    expect(screen.getByRole('button', { name: 'Type: Expense' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Account: HSBC Checking' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Category: Dining / Coffee' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ledger tag: Daily' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledWith({
      id: 'tx-edit',
      type: 'expense',
      amount: 86.51,
      currency: 'USD',
      description: 'Client coffee',
      date: '2026-07-06',
      source_account_id: 'acc-hkd',
      destination_account_id: null,
      category_id: 'cat-coffee',
      tags: ['audit', 'Daily Expenses'],
      exclude_from_ei: true,
    })
    expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()
    expect(onCreated).toHaveBeenCalledTimes(1)
    expect(toastMocks.success).toHaveBeenCalledWith('Transaction updated', {
      icon: toastIcons.edit,
      description: 'Client coffee',
      action: expect.objectContaining({ props: expect.objectContaining({ children: 'View' }) }),
      cancel: undefined,
      duration: 5_000,
    })
  })

  it('offers revision-safe Undo for a saved edit', async () => {
    transactionApiMocks.updateMutateAsync.mockResolvedValue({
      success: true,
      transaction: { id: 'tx-edit', journal_entry_id: 'journal-new' },
    })
    const user = userEvent.setup()
    renderForm({ transaction: EDIT_TRANSACTION })
    await user.clear(screen.getByRole('textbox', { name: 'Description' }))
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Changed coffee')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(toastMocks.success).toHaveBeenCalledWith(
        'Transaction updated',
        expect.objectContaining({
          cancel: expect.objectContaining({ props: expect.objectContaining({ children: 'Undo' }) }),
        })
      )
    )
    const options = toastMocks.success.mock.calls[0][1]
    options.cancel.props.onClick()
    await waitFor(() =>
      expect(transactionApiMocks.undoUpdatedTransaction).toHaveBeenCalledWith(
        'tx-edit',
        'journal-new',
        expect.objectContaining({ description: 'Client coffee' }),
        ['description']
      )
    )
  })

  it('allows metadata-only edits for a posted subscription while locking accounting fields', async () => {
    const user = userEvent.setup()
    renderForm({
      transaction: {
        ...EDIT_TRANSACTION,
        subscription_id: 'subscription-1',
        subscription_name: 'Spotify Premium',
      },
    })

    expect(screen.getByRole('textbox', { name: 'Amount' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Type: Expense' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Account: HSBC Checking' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: 'Description' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Category: Dining / Coffee' })).toBeEnabled()

    await user.clear(screen.getByRole('textbox', { name: 'Description' }))
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Spotify Premium')
    await user.click(screen.getByRole('button', { name: 'Category: Dining / Coffee' }))
    await user.type(screen.getByPlaceholderText('Search categories…'), 'coffee')
    await user.click(screen.getByRole('button', { name: 'Work / Coffee' }))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledWith({
      id: 'tx-edit',
      description: 'Spotify Premium',
      category_id: 'cat-work-coffee',
      tags: ['audit', 'Daily Expenses'],
      exclude_from_budget: false,
      exclude_from_ei: true,
    })
  })

  it('edits transfers in the shared send and receive money panel', async () => {
    const user = userEvent.setup()
    renderForm({ transaction: EDIT_TRANSFER_TRANSACTION })

    expect(screen.getByTestId('transfer-money-panel')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveValue('780')
    expect(screen.getByRole('textbox', { name: 'Received amount' })).toHaveValue('100')
    expect(screen.getByRole('button', { name: 'From account: HSBC Checking' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'To account: US Wallet' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Swap source and destination accounts' }))

    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveValue('100')
    expect(screen.getByRole('textbox', { name: 'Received amount' })).toHaveValue('780')
    expect(screen.getByRole('button', { name: 'From account: US Wallet' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'To account: HSBC Checking' })).toBeInTheDocument()
  })

  it('preserves a source-linked entry kind while clearing stale FX settlement on edit', async () => {
    const user = userEvent.setup()
    renderForm({ transaction: EDIT_TRANSACTION })

    await user.clear(screen.getByRole('textbox', { name: 'Amount' }))
    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '90')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.updateMutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'tx-edit',
        amount: 90,
        entry_kind: 'subscription_charge',
        original_amount: 90,
        original_currency: 'USD',
        settled_amount: null,
        settled_currency: null,
        executed_fx_rate: null,
        fx_fee_amount: null,
        fx_fee_currency: null,
        fx_rate_source: null,
      })
    )
  })

  it('allows selecting a parent category from the same submenu as its children', async () => {
    const user = userEvent.setup()
    renderForm({ initialCategoryId: 'cat-dining' })

    expect(screen.getByRole('button', { name: 'Category: Dining' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Category: Dining' }))

    const workParent = screen.getByRole('button', { name: /^Work/ })
    expect(workParent).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: 'Work / Coffee' })).not.toBeInTheDocument()

    await user.hover(workParent)

    await waitFor(() => {
      expect(workParent).toHaveAttribute('aria-expanded', 'true')
    })
    const submenu = screen.getByLabelText('Choose Work category')
    fireEvent.click(within(submenu).getByRole('button', { name: 'Work' }))

    expect(screen.getByRole('button', { name: 'Category: Work' })).toBeInTheDocument()
  })

  it('searches categories by full path without requiring submenu navigation', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Category: Choose category' }))
    await user.type(screen.getByPlaceholderText('Search categories…'), 'coffee')

    expect(screen.getByRole('button', { name: 'Dining / Coffee' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Work / Coffee' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Dining$/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Dining / Coffee' }))

    expect(screen.getByRole('button', { name: 'Category: Dining / Coffee' })).toBeInTheDocument()
  })

  it('offers four date choices and opens custom selection on the previous and current months', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Date: Today' }))

    const customOption = screen.getByRole('button', { name: 'Custom…' })
    expect(customOption.querySelector('svg[data-vestry-icon="calendar"]')).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Date: Today' }).querySelector('svg[data-vestry-icon="calendar"]')).not.toBeNull()
    expect(customOption).toBeInTheDocument()
    expect(customOption.querySelector('svg')).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Today/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Yesterday/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Tomorrow/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Custom…' }))

    const calendar = screen.getByTestId('transaction-date-calendar')
    const now = new Date()
    const previousMonth = new Date(now.getFullYear(), now.getMonth() - 1, 1)
    const monthFormatter = new Intl.DateTimeFormat('en-US', {
      month: 'long',
      year: 'numeric',
    })
    expect(within(calendar).getByText(monthFormatter.format(previousMonth))).toBeInTheDocument()
    expect(within(calendar).getByText(monthFormatter.format(now))).toBeInTheDocument()
    expect(calendar.querySelector('[data-slot="calendar"]')).toHaveClass('w-full')

    const customDate = new Date(previousMonth.getFullYear(), previousMonth.getMonth(), 15)
    const customInput = `${String(customDate.getDate()).padStart(2, '0')}.${String(
      customDate.getMonth() + 1
    ).padStart(2, '0')}.${customDate.getFullYear()}`
    const customDateInput = screen.getByLabelText('Transaction date')
    fireEvent.change(customDateInput, { target: { value: '2026-02-31' } })
    expect(customDateInput).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Save date' })).toBeDisabled()

    fireEvent.change(customDateInput, {
      target: { value: customInput },
    })
    expect(screen.getByRole('dialog', { name: 'Set transaction date' })).toHaveClass(
      '[font-family:var(--font-family-sans)]'
    )
    expect(calendar.querySelector('[data-slot="calendar"]')).toHaveClass(
      '[font-family:var(--font-family-sans)]'
    )
    const dayButtons = Array.from(calendar.querySelectorAll<HTMLButtonElement>('button[data-day]'))
    const selectedDayButton = dayButtons.find(
      (button) => button.dataset.day === customDate.toLocaleDateString()
    )
    const todayButton = dayButtons.find(
      (button) => button.dataset.day === new Date().toLocaleDateString()
    )
    const selectedDayHighlight = selectedDayButton?.querySelector('[data-day-highlight]')
    const todayHighlight = todayButton?.querySelector('[data-day-highlight]')
    expect(selectedDayButton).not.toHaveClass('bg-primary')
    expect(selectedDayHighlight).toHaveClass('size-7', 'bg-primary', 'text-primary-foreground')
    expect(todayButton).toHaveAttribute('data-today', 'true')
    expect(todayHighlight).toHaveClass('size-7', 'bg-muted', 'font-medium', 'text-foreground')
    await user.click(screen.getByRole('button', { name: 'Save date' }))

    const customLabel = new Intl.DateTimeFormat('en-US', {
      month: 'short',
      day: 'numeric',
      year: customDate.getFullYear() === now.getFullYear() ? undefined : 'numeric',
    }).format(customDate)
    expect(screen.getByRole('button', { name: `Date: ${customLabel}` })).toBeInTheDocument()
  })

  it('supports switching transaction type from the Vestry selection menu', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Type: Expense' }))
    expect(screen.getByLabelText('Choose transaction type')).toBeInTheDocument()
    expect(screen.queryByText('Money leaving an account')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Income' }))

    expect(screen.getByRole('button', { name: 'Type: Income' })).toBeInTheDocument()
  })

  it('submits a locked, prefilled Goal transfer through the shared composer without another confirmation', async () => {
    const user = userEvent.setup()
    renderForm({
      initialType: 'transfer',
      initialSourceAccountId: 'goal-account',
      initialDescription: 'Release funds from Japan trip',
      additionalAccounts: [
        {
          id: 'goal-account',
          name: 'Japan trip account',
          type: 'asset',
          currency_code: 'HKD',
        },
      ],
      lockType: true,
      lockSourceAccount: true,
    })

    expect(screen.getByRole('button', { name: 'Type: Transfer' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'From account: Japan trip account' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue(
      'Release funds from Japan trip'
    )

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '500')
    await choosePickerOption(/^To account:/, 'HSBC Checking')
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))

    await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'transfer',
        amount: 500,
        source_account_id: 'goal-account',
        destination_account_id: 'acc-hkd',
      })
    )
    expect(screen.queryByText(/Confirm contribution|Confirm release|Review transfer/)).toBeNull()
  })

  it('shows account names and thumbnails without trailing card digits in account options', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Account: Choose account' }))

    const visaRow = screen.getByRole('button', { name: /HSBC Checking/ })
    const mastercardRow = screen.getByRole('button', { name: /HKD Savings/ })
    const unionpayRow = screen.getByRole('button', { name: /CNY UnionPay/ })
    const genericRow = screen.getByRole('button', { name: /US Wallet/ })

    expect(visaRow.querySelector('[data-card-thumbnail]')).toBeInTheDocument()
    expect(mastercardRow.querySelector('[data-card-thumbnail]')).toBeInTheDocument()
    expect(unionpayRow.querySelector('[data-card-thumbnail]')).toBeInTheDocument()
    expect(genericRow).toHaveTextContent('US Wallet')
    expect(visaRow).not.toHaveTextContent(/••••|3197/)
    expect(mastercardRow).not.toHaveTextContent(/••••|4444/)
    expect(unionpayRow).not.toHaveTextContent(/••••|1785/)
  })

  it('keeps wheel and touch scrolling inside a long account picker', async () => {
    const sourceAccounts = Array.from({ length: 12 }, (_, index) => ({
      ...ACCOUNTS_DATA.source_accounts[index % ACCOUNTS_DATA.source_accounts.length],
      id: `account-${index}`,
      name: `Account ${index + 1}`,
    }))
    transactionApiMocks.useTransactionAccounts.mockReturnValue({
      data: {
        // biome-ignore lint/style/useNamingConvention: Mirrors the backend account-picker contract.
        source_accounts: sourceAccounts,
        // biome-ignore lint/style/useNamingConvention: Mirrors the backend account-picker contract.
        destination_accounts: sourceAccounts,
      },
      isLoading: false,
    })
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Account: Choose account' }))

    const accountList = screen.getByTestId('account-picker-list')
    expect(accountList).toHaveClass(
      'min-h-0',
      'flex-1',
      'overflow-y-auto',
      'touch-pan-y',
      'overscroll-contain'
    )
    const documentWheelListener = vi.fn()
    document.addEventListener('wheel', documentWheelListener)
    fireEvent.wheel(accountList, { deltaY: 120 })
    document.removeEventListener('wheel', documentWheelListener)
    expect(documentWheelListener).not.toHaveBeenCalled()
  })

  it('preserves an explicitly selected currency when an account is chosen later', async () => {
    const user = userEvent.setup()
    renderForm({ initialCategoryId: 'cat-coffee', initialTag: 'Daily Expenses' })

    await user.click(screen.getByRole('combobox', { name: 'Currency' }))
    await user.click(await screen.findByRole('button', { name: 'USD' }))
    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '100')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Foreign expense')
    await choosePickerOption(/^Account:/, 'HSBC Checking')
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))

    await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        amount: 100,
        currency: 'USD',
        source_account_id: 'acc-hkd',
      })
    )
  })

  it('requests suggestions only on click and hides them when the input changes', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      data: {
        top_accounts: [{ id: 'acc-hkd', name: 'HSBC Checking' }],
        top_categories: [],
        suggested_tags: [],
      },
      isFetching: false,
      refetch: transactionApiMocks.refetchSuggestions,
    })
    renderForm()

    expect(screen.getByRole('button', { name: 'Quick suggestions' })).toBeDisabled()
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Morning coffee')
    expect(transactionApiMocks.refetchSuggestions).not.toHaveBeenCalled()
    expect(
      screen.queryByRole('button', { name: 'Use suggested account: HSBC Checking' })
    ).not.toBeInTheDocument()
    expect(
      transactionApiMocks.useBookkeepingSuggestions.mock.calls.every(
        ([input]) => input.enabled === false
      )
    ).toBe(true)

    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))
    expect(transactionApiMocks.refetchSuggestions).toHaveBeenCalledTimes(1)
    expect(
      screen.getByRole('button', { name: 'Use suggested account: HSBC Checking' })
    ).toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    expect(transactionApiMocks.refetchSuggestions).toHaveBeenCalledTimes(1)
    expect(
      screen.queryByRole('button', { name: 'Use suggested account: HSBC Checking' })
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))
    expect(transactionApiMocks.refetchSuggestions).toHaveBeenCalledTimes(2)
  })

  it('animates Quick suggestions only while a suggestion match is in flight', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: undefined,
      isFetching: false,
      isError: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '59')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Breakfast')
    transactionApiMocks.refetchSuggestions.mockImplementation(() => {
      transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
        refetch: transactionApiMocks.refetchSuggestions,
        data: undefined,
        isFetching: true,
        isError: false,
      })
    })
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    await waitFor(
      () => {
        expect(screen.getByTestId('vestry-intelligence-logo')).toHaveAttribute(
          'data-matching',
          'true'
        )
        expect(screen.getByTestId('quick-suggestions-bulb-pulse')).toBeInTheDocument()
        expect(
          screen.getByTestId('quick-suggestions-bulb-pulse').querySelectorAll('path')
        ).toHaveLength(4)
        expect(screen.getByTestId('vestry-intelligence-logo')).not.toHaveClass('animate-spin')
        expect(screen.getByText('Quick suggestions')).toHaveClass('bg-clip-text', 'text-[13px]')
        expect(screen.getByLabelText('Matching account')).toBeInTheDocument()
        expect(screen.getByLabelText('Matching category')).toBeInTheDocument()
        expect(screen.getByLabelText('Matching ledger tag')).toBeInTheDocument()
      },
      { timeout: 1_500 }
    )
  })

  it('keeps suggestion failures non-blocking and offers an explicit retry', async () => {
    const user = userEvent.setup()
    const refetch = vi.fn()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      data: undefined,
      isFetching: false,
      isError: true,
      refetch,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '1800')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), '皮肤科医生')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    expect(await screen.findByText('Suggestions unavailable', {}, { timeout: 1_500 })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Add transaction' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(refetch).toHaveBeenCalledTimes(2)
  })

  it('offers a suggested title pill in the header and applies it on accept', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: {
        confidence: 'high',
        top_account_confidence: 'none',
        top_category_confidence: 'none',
        tag_confidence: 'none',
        title_confidence: 'medium',
        match_count: 2,
        match_basis: 'text_similarity',
        top_accounts: [],
        top_categories: [],
        suggested_tags: [],
        suggested_title: 'Morning coffee',
      },
      isFetching: false,
      isError: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'today morning coffee 48')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    const pill = await screen.findByTestId('transaction-title-suggestion', {}, { timeout: 1_500 })
    expect(pill).toHaveTextContent('Morning coffee')

    await user.click(screen.getByRole('button', { name: 'Use suggested title: Morning coffee' }))
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('Morning coffee')
    expect(screen.queryByTestId('transaction-title-suggestion')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Morning coffee' })).toBeInTheDocument()
  })

  it('dismisses a suggested title pill without changing the description', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: {
        confidence: 'medium',
        top_account_confidence: 'none',
        top_category_confidence: 'none',
        tag_confidence: 'none',
        title_confidence: 'medium',
        match_count: 1,
        match_basis: 'text_similarity',
        top_accounts: [],
        top_categories: [],
        suggested_tags: [],
        suggested_title: 'Lunch with friends',
      },
      isFetching: false,
      isError: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '120')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'lunch 120 friends')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    await screen.findByTestId('transaction-title-suggestion', {}, { timeout: 1_500 })
    await user.click(screen.getByRole('button', { name: 'Dismiss suggested title' }))

    expect(screen.queryByTestId('transaction-title-suggestion')).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('lunch 120 friends')
  })

  it('shows low-confidence suggestions from description alone and applies them on selection', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: {
        confidence: 'high',
        top_account_confidence: 'low',
        top_category_confidence: 'low',
        tag_confidence: 'low',
        match_count: 4,
        match_basis: 'text_similarity',
        top_accounts: [{ id: 'acc-hkd', name: 'HSBC Checking', count: 4, score: 0.94 }],
        top_categories: [
          {
            id: 'cat-coffee',
            name: 'Coffee',
            path: 'Dining / Coffee',
            count: 3,
            score: 0.88,
          },
        ],
        suggested_tags: ['Daily Expenses'],
      },
      isFetching: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Morning coffee')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    await waitFor(
      () => {
        expect(transactionApiMocks.useBookkeepingSuggestions).toHaveBeenCalledWith({
          query: 'Morning coffee',
          amount: null,
          type: 'expense',
          enabled: false,
        })
        expect(
          screen.getByRole('button', { name: 'Use suggested account: HSBC Checking' })
        ).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Use suggested category: Dining / Coffee' })
        ).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Use suggested ledger tag: Daily' })
        ).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Account: Choose account' })).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Category: Choose category' })
        ).toBeInTheDocument()
      },
      { timeout: 1_500 }
    )

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose an account.')
    expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()

    await user.click(
      await screen.findByRole('button', { name: 'Use suggested account: HSBC Checking' })
    )
    await user.click(
      screen.getByRole('button', { name: 'Use suggested category: Dining / Coffee' })
    )
    await user.click(screen.getByRole('button', { name: 'Use suggested ledger tag: Daily' }))

    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        source_account_id: 'acc-hkd',
        category_id: 'cat-coffee',
        tags: ['Daily Expenses'],
      })
    )
  })

  it('does not replace a field the user selected before suggestions arrive', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: {
        confidence: 'medium',
        top_account_confidence: 'medium',
        top_category_confidence: 'none',
        tag_confidence: 'none',
        match_count: 1,
        match_basis: 'jev_choice',
        top_accounts: [{ id: 'acc-hkd', name: 'HSBC Checking', count: 0, score: null }],
        top_categories: [],
        suggested_tags: [],
      },
      isFetching: false,
    })
    renderForm()

    await choosePickerOption(/^Account:/, 'HKD Savings')
    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Morning coffee')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Account: HKD Savings' })).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: 'Use suggested account: HSBC Checking' })
      ).toBeInTheDocument()
    })
  })

  it('never renders backend workflow markers as ledger-tag suggestions', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      refetch: transactionApiMocks.refetchSuggestions,
      data: {
        confidence: 'medium',
        top_account_confidence: 'none',
        top_category_confidence: 'none',
        tag_confidence: 'high',
        match_count: 1,
        match_basis: 'text_similarity',
        top_accounts: [],
        top_categories: [],
        suggested_tags: ['subscription', 'credit-card-payment'],
      },
      isFetching: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '80')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Linear subscription')
    await user.click(screen.getByRole('button', { name: 'Quick suggestions' }))

    await waitFor(
      () => {
        expect(transactionApiMocks.useBookkeepingSuggestions).toHaveBeenCalledWith(
          expect.objectContaining({ enabled: false })
        )
      },
      { timeout: 1_500 }
    )
    expect(
      screen.queryByRole('button', { name: 'Use suggested ledger tag: subscription' })
    ).not.toBeInTheDocument()
    expect(screen.queryByText('credit-card-payment')).not.toBeInTheDocument()
  })

  it('keeps invalid drafts open and reports the first actionable validation error', async () => {
    const user = userEvent.setup()
    const { onCreated } = renderForm()

    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter an amount greater than zero.')
    expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '10')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Lunch')
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose an account.')
    expect(onCreated).not.toHaveBeenCalled()
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('Lunch')
  })

  it.each(['expense', 'income'] as const)(
    'requires account and category, with a budget tag only for expense (%s)',
    async (type) => {
      const user = userEvent.setup()
      renderForm({ initialType: type })
      await user.type(screen.getByRole('textbox', { name: 'Amount' }), '25')
      await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Required fields')
      const submit = screen.getByRole('button', { name: 'Add transaction' })
      await user.click(submit)
      for (const name of [/^Account:/, /^Category:/, ...(type === 'expense' ? [/^Ledger tag:/] : [])]) {
        expect(screen.getByRole('button', { name })).toHaveAttribute('aria-invalid', 'true')
      }
      expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()
      await choosePickerOption(/^Account:/, 'HSBC Checking')
      expect(screen.getByRole('button', { name: /^Account:/ })).toHaveAttribute(
        'aria-invalid',
        'false'
      )
      await user.click(submit)
      expect(screen.getByRole('alert')).toHaveTextContent('Choose a category.')
      await user.click(screen.getByRole('button', { name: /^Category:/ }))
      expect(screen.queryByText('No category')).not.toBeInTheDocument()
      await user.type(
        screen.getByPlaceholderText('Search categories…'),
        type === 'expense' ? 'Dining / Coffee' : 'Salary'
      )
      await user.click(
        screen.getByRole('button', {
          name: type === 'expense' ? 'Dining / Coffee' : 'Income / Salary',
        })
      )
      expect(screen.getByRole('button', { name: /^Category:/ })).toHaveAttribute(
        'aria-invalid',
        'false'
      )
      if (type === 'expense') {
        await user.click(submit)
        expect(screen.getByRole('alert')).toHaveTextContent('Choose a ledger tag.')
        expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()
        await user.click(screen.getByRole('button', { name: /^Ledger tag:/ }))
        expect(screen.queryByText('No tag')).not.toBeInTheDocument()
        await user.click(screen.getByRole('button', { name: 'Daily' }))
        expect(screen.getByRole('button', { name: /^Ledger tag:/ })).toHaveAttribute(
          'aria-invalid',
          'false'
        )
        await user.click(submit)
      } else {
        await choosePickerOption(/^Ledger tag:/, 'No tag')
        await user.click(submit)
      }
      await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
      expect(transactionApiMocks.mutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          type,
          source_account_id: 'acc-hkd',
          category_id: type === 'expense' ? 'cat-coffee' : 'cat-salary',
          tags: type === 'expense' ? ['Daily Expenses'] : [],
        })
      )
    }
  )

  it('collects the actual received amount for a cross-currency transfer', async () => {
    const user = userEvent.setup()
    const { onCreated } = renderForm({ initialTag: 'Daily Expenses' })

    await user.click(screen.getByRole('button', { name: 'Type: Expense' }))
    await user.click(screen.getByText('Transfer'))

    expect(screen.getByTestId('transaction-create-form')).toHaveAttribute(
      'data-transaction-type',
      'transfer'
    )
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveClass('min-h-16', 'flex-1')
    expect(screen.getByRole('textbox', { name: 'Description' })).not.toHaveClass(
      'h-16',
      'shrink-0',
      'min-h-24'
    )
    const transferPanel = screen.getByTestId('transfer-money-panel')
    expect(transferPanel).not.toHaveClass('border')
    expect(transferPanel.querySelectorAll('section')).toHaveLength(2)
    expect(transferPanel).toContainElement(
      screen.getByRole('button', { name: 'From account: Choose from account' })
    )
    expect(transferPanel).toContainElement(
      screen.getByRole('button', { name: 'To account: Choose to account' })
    )
    expect(screen.getByTestId('transfer-money-divider')).toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '780')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Move to US wallet')
    await choosePickerOption(/^From account:/, 'HSBC Checking')
    await choosePickerOption(/^To account:/, 'US Wallet')

    expect(screen.queryByText(/^Available /)).not.toBeInTheDocument()
    expect(screen.queryByText(/Actual amount credited to/)).not.toBeInTheDocument()
    expect(screen.getByText('1 HKD = 0.1282 USD')).toBeInTheDocument()
    expect(
      screen.getByTestId('transfer-money-panel').querySelectorAll('[data-currency-amount-input]')
    ).toHaveLength(2)
    const receivedAmountInput = screen.getByRole('textbox', { name: 'Received amount' })
    await waitFor(() => expect(receivedAmountInput).toHaveValue('100.00'))
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))

    await waitFor(() => expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1))
    expect(transactionApiMocks.mutateAsync).toHaveBeenCalledWith({
      type: 'transfer',
      amount: 780,
      currency: 'HKD',
      original_amount: 780,
      original_currency: 'HKD',
      settled_amount: 100,
      settled_currency: 'USD',
      description: 'Move to US wallet',
      date: getLocalDateKey(),
      source_account_id: 'acc-hkd',
      destination_account_id: 'acc-usd',
      category_id: null,
      tags: [],
    })
    expect(onCreated).toHaveBeenCalledTimes(1)
  })

  it('keeps a manually edited received amount when the source amount changes', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Type: Expense' }))
    await user.click(screen.getByText('Transfer'))
    const amountInput = screen.getByRole('textbox', { name: 'Amount' })
    await user.type(amountInput, '780')
    await choosePickerOption(/^From account:/, 'HSBC Checking')
    await choosePickerOption(/^To account:/, 'US Wallet')

    const receivedAmountInput = screen.getByRole('textbox', { name: 'Received amount' })
    await waitFor(() => expect(receivedAmountInput).toHaveValue('100.00'))
    await user.clear(receivedAmountInput)
    await user.type(receivedAmountInput, '90')
    await user.clear(amountInput)
    await user.type(amountInput, '800')

    expect(receivedAmountInput).toHaveValue('90')
  })

  it('guards against duplicate submits and does not close on an unsuccessful response', async () => {
    const user = userEvent.setup()
    let resolveMutation: ((value: { success: boolean; message: string }) => void) | undefined
    transactionApiMocks.mutateAsync.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveMutation = resolve
        })
    )
    const { onCreated } = renderForm({
      initialCategoryId: 'cat-coffee',
      initialTag: 'Daily Expenses',
    })

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '25')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Taxi')
    await choosePickerOption(/^Account:/, 'HSBC Checking')

    const form = screen.getByTestId('transaction-create-form')
    fireEvent.submit(form)
    fireEvent.submit(form)
    expect(transactionApiMocks.mutateAsync).toHaveBeenCalledTimes(1)

    resolveMutation?.({ success: false, message: 'Ledger rejected the transaction' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Ledger rejected the transaction')
    expect(onCreated).not.toHaveBeenCalled()
    expect(screen.getByRole('textbox', { name: 'Description' })).toHaveValue('Taxi')
  })

  it('disables the primary action while the mutation is pending', () => {
    transactionApiMocks.useCreateTransaction.mockReturnValue({
      mutateAsync: transactionApiMocks.mutateAsync,
      isPending: true,
    })
    renderForm()

    expect(screen.getByRole('button', { name: 'Add transaction' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Add transaction' })).toHaveAttribute(
      'aria-busy',
      'true'
    )
  })
})
