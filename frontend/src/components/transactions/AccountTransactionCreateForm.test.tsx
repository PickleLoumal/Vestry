import { Dialog, DialogContent } from '@/components/ui/dialog'
import type { CategoryRecord } from '@/features/categories/types'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const transactionApiMocks = vi.hoisted(() => ({
  useAccountsForType: vi.fn(),
  useBookkeepingSuggestions: vi.fn(),
  useCreateTransaction: vi.fn(),
  mutateAsync: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
}))

vi.mock('./api', () => ({
  useAccountsForType: transactionApiMocks.useAccountsForType,
  useBookkeepingSuggestions: transactionApiMocks.useBookkeepingSuggestions,
  useCreateTransaction: transactionApiMocks.useCreateTransaction,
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

vi.mock('@/components/ai-elements/shimmer', () => ({
  Shimmer: ({ children, className }: { children: string; className?: string }) => (
    <span className={`bg-clip-text ${className ?? ''}`}>{children}</span>
  ),
}))

import { AccountTransactionCreateForm } from './AccountTransactionCreateForm'

const ACCOUNTS_DATA = {
  source_accounts: [
    {
      id: 'acc-hkd',
      name: 'HSBC Checking',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 12345.67,
      card_network: 'visa',
      card_last4: '3197',
    },
    {
      id: 'acc-hkd-savings',
      name: 'HKD Savings',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 5000,
    },
    {
      id: 'acc-usd',
      name: 'US Wallet',
      type: 'asset',
      currency_code: 'USD',
      current_balance: 800,
    },
  ],
  destination_accounts: [
    {
      id: 'acc-hkd',
      name: 'HSBC Checking',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 12345.67,
    },
    {
      id: 'acc-hkd-savings',
      name: 'HKD Savings',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 5000,
    },
    {
      id: 'acc-usd',
      name: 'US Wallet',
      type: 'asset',
      currency_code: 'USD',
      current_balance: 800,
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

function renderForm(props: Partial<ComponentProps<typeof AccountTransactionCreateForm>> = {}) {
  const onCancel = vi.fn()
  const onCreated = vi.fn()
  render(
    <Dialog open>
      <DialogContent className="flex p-0">
        <AccountTransactionCreateForm
          categories={CATEGORIES}
          onCancel={onCancel}
          onCreated={onCreated}
          {...props}
        />
      </DialogContent>
    </Dialog>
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
    transactionApiMocks.useAccountsForType.mockReturnValue({
      data: ACCOUNTS_DATA,
      isLoading: false,
    })
    transactionApiMocks.mutateAsync.mockResolvedValue({
      success: true,
      message: 'Transaction created successfully',
    })
    transactionApiMocks.useCreateTransaction.mockReturnValue({
      mutateAsync: transactionApiMocks.mutateAsync,
      isPending: false,
    })
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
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

  it('creates an expense with the local date, account currency, leaf category ID, and no implicit tag', async () => {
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
    ).not.toHaveClass('border-t')
    const typePill = screen.getByRole('button', { name: 'Type: Expense' })
    expect(typePill).toHaveClass('h-[26px]', 'border-0')
    expect(typePill.querySelectorAll('svg')).toHaveLength(1)
    expect(screen.getByText('Transactions').closest('span')).toHaveClass('h-[26px]', 'border-0')
    expect(screen.getByRole('combobox', { name: 'Currency' })).toHaveClass('h-12')
    expect(screen.getByText('Quick suggestions')).toHaveClass('text-[13px]')
    expect(screen.getByTestId('vestry-intelligence-logo')).toHaveAttribute('data-matching', 'false')
    expect(screen.getByTestId('vestry-intelligence-logo').querySelector('img')).toHaveClass(
      'scale-[1.42]',
      '-translate-x-[3%]'
    )
    expect(screen.queryByText('Vestry Intelligence')).not.toBeInTheDocument()
    expect(screen.queryByText('Details')).not.toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '42.50')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Coffee with client')
    await choosePickerOption(/^Account:/, 'HSBC Checking')

    expect(document.querySelector('[data-card-network="visa"]')).not.toBeNull()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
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
      tags: [],
    })
    expect(payload).not.toHaveProperty('category_name')
    expect(onCreated).toHaveBeenCalledTimes(1)
    expect(toastMocks.success).toHaveBeenCalledWith('Transaction added', {
      description: 'Coffee with client',
    })
  })

  it('treats parent categories as group headings and writes only a selected leaf path', async () => {
    const user = userEvent.setup()
    renderForm({ initialCategoryId: 'cat-dining' })

    expect(screen.getByRole('button', { name: 'Category: Choose category' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Category: Choose category' }))

    expect(screen.getByText('Dining')).toHaveAttribute('cmdk-group-heading')
    expect(screen.getByText('Dining / Coffee')).toBeInTheDocument()
    expect(screen.getByText('Work / Coffee')).toBeInTheDocument()
    await user.click(screen.getByText('Work / Coffee'))

    expect(screen.getByRole('button', { name: 'Category: Work / Coffee' })).toBeInTheDocument()
  })

  it('supports switching transaction type with the keyboard', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('button', { name: 'Type: Expense' }))
    expect(screen.getByLabelText('Choose transaction type')).toHaveFocus()
    await user.keyboard('{ArrowDown}{Enter}')

    expect(screen.getByRole('button', { name: 'Type: Income' })).toBeInTheDocument()
  })

  it('preserves an explicitly selected currency when an account is chosen later', async () => {
    const user = userEvent.setup()
    renderForm()

    await user.click(screen.getByRole('combobox', { name: 'Currency' }))
    await user.click(await screen.findByRole('option', { name: 'USD' }))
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

  it('animates Quick suggestions only while a suggestion match is in flight', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      data: undefined,
      isFetching: true,
      isError: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '59')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Breakfast')

    await waitFor(
      () => {
        expect(screen.getByTestId('vestry-intelligence-logo')).toHaveAttribute(
          'data-matching',
          'true'
        )
        expect(
          screen.getByTestId('vestry-intelligence-logo').querySelector('.vestry-thinking-mark')
        ).not.toBeNull()
        expect(screen.getByTestId('vestry-intelligence-logo')).not.toHaveClass('animate-spin')
        expect(screen.getByText('Quick suggestions')).toHaveClass('bg-clip-text', 'text-[13px]')
      },
      { timeout: 1_500 }
    )
  })

  it('previews suggestions as candidates and writes them only after explicit selection', async () => {
    const user = userEvent.setup()
    transactionApiMocks.useBookkeepingSuggestions.mockReturnValue({
      data: {
        confidence: 'high',
        top_account_confidence: 'high',
        top_category_confidence: 'medium',
        tag_confidence: 'high',
        match_count: 4,
        match_basis: 'text_similarity',
        top_account: { id: 'acc-hkd', name: 'HSBC Checking', count: 4, score: 0.94 },
        top_category: {
          id: 'cat-coffee',
          name: 'Coffee',
          path: 'Dining / Coffee',
          count: 3,
          score: 0.88,
        },
        suggested_tags: ['Daily Expenses'],
      },
      isFetching: false,
    })
    renderForm()

    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Morning coffee')

    await waitFor(
      () => {
        expect(transactionApiMocks.useBookkeepingSuggestions).toHaveBeenCalledWith({
          query: 'Morning coffee',
          amount: 48,
          type: 'expense',
          enabled: true,
        })
        expect(
          screen.getByRole('button', { name: 'Use suggested account: HSBC Checking' })
        ).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Use suggested category: Dining / Coffee' })
        ).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Use suggested ledger tag: Daily Expenses' })
        ).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Account: Choose account' })).toBeInTheDocument()
        expect(
          screen.getByRole('button', { name: 'Category: Choose category' })
        ).toBeInTheDocument()
      },
      { timeout: 1_500 }
    )

    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose an account.')
    expect(transactionApiMocks.mutateAsync).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Use suggested account: HSBC Checking' }))
    await user.click(
      screen.getByRole('button', { name: 'Use suggested category: Dining / Coffee' })
    )
    await user.click(
      screen.getByRole('button', { name: 'Use suggested ledger tag: Daily Expenses' })
    )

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
      data: {
        confidence: 'medium',
        top_account_confidence: 'medium',
        top_category_confidence: 'none',
        tag_confidence: 'none',
        match_count: 1,
        match_basis: 'glm_rerank',
        top_account: { id: 'acc-hkd', name: 'HSBC Checking', count: 0, score: null },
        top_category: null,
        suggested_tags: [],
      },
      isFetching: false,
    })
    renderForm()

    await choosePickerOption(/^Account:/, 'HKD Savings')
    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '48')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Morning coffee')

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Account: HKD Savings' })).toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: 'Use suggested account: HSBC Checking' })
      ).not.toBeInTheDocument()
    })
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

  it('collects the actual received amount for a cross-currency transfer', async () => {
    const user = userEvent.setup()
    const { onCreated } = renderForm({ initialTag: 'Daily Expenses' })

    await user.click(screen.getByRole('button', { name: 'Type: Expense' }))
    await user.click(screen.getByText('Transfer'))
    await user.type(screen.getByRole('textbox', { name: 'Amount' }), '780')
    await user.type(screen.getByRole('textbox', { name: 'Description' }), 'Move to US wallet')
    await choosePickerOption(/^From account:/, 'HSBC Checking')
    await choosePickerOption(/^To account:/, 'US Wallet')

    expect(screen.getByRole('textbox', { name: 'Received amount' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add transaction' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the amount received in USD.')

    await user.type(screen.getByRole('textbox', { name: 'Received amount' }), '100')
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

  it('guards against duplicate submits and does not close on an unsuccessful response', async () => {
    const user = userEvent.setup()
    let resolveMutation: ((value: { success: boolean; message: string }) => void) | undefined
    transactionApiMocks.mutateAsync.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveMutation = resolve
        })
    )
    const { onCreated } = renderForm()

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

    expect(screen.getByRole('button', { name: /Adding…/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Adding…/ })).toHaveAttribute('aria-busy', 'true')
  })
})
