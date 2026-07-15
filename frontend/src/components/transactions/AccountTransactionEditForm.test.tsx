import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Prevent localStorage access at module init (ApiClient singleton)
vi.mock('@/shared/api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  ApiClient: vi.fn(),
}))

// ─── Hoisted mocks ────────────────────────────────────────────────────────────

const transactionApiMocks = vi.hoisted(() => ({
  useAccountsForType: vi.fn(),
  useUpdateTransaction: vi.fn(),
  useDeleteTransaction: vi.fn(),
}))

const categoriesApiMocks = vi.hoisted(() => ({
  useListCategoriesCategoriesGet: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    useAccountsForType: transactionApiMocks.useAccountsForType,
    useUpdateTransaction: transactionApiMocks.useUpdateTransaction,
    useDeleteTransaction: transactionApiMocks.useDeleteTransaction,
  }
})

vi.mock('@/shared/api/generated/endpoints/categories/categories', async () => {
  const actual = await vi.importActual<
    typeof import('@/shared/api/generated/endpoints/categories/categories')
  >('@/shared/api/generated/endpoints/categories/categories')
  return {
    ...actual,
    useListCategoriesCategoriesGet: categoriesApiMocks.useListCategoriesCategoriesGet,
  }
})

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

// ─── Fixtures ─────────────────────────────────────────────────────────────────

const ACCOUNTS_DATA = {
  source_accounts: [
    {
      id: 'acc-1',
      name: 'HSBC Checking',
      type: 'asset',
      currency_code: 'HKD',
      current_balance: 0,
      card_network: 'visa',
      card_last4: '3197',
    },
  ],
  destination_accounts: [
    { id: 'acc-2', name: 'Savings', type: 'asset', currency_code: 'HKD', current_balance: 0 },
  ],
}

const BUSINESS_TAGS_PAYLOAD = {
  tags: [
    { tag: '固定支出', count: 10 },
    { tag: '日常开支', count: 25 },
    { tag: '意外支出', count: 3 },
  ],
  total_transactions_with_business_tag: 38,
}

const BASE_TRANSACTION = {
  id: 'tx-1',
  type: 'expense' as const,
  amount: 150,
  description: 'Test transaction',
  date: '2026-04-07',
  currency: 'HKD',
  source_account: 'HSBC Checking',
  source_account_id: 'acc-1',
  destination_account: null,
  destination_account_id: null,
  category_id: null,
  category_name: null,
  category_path: null,
  tags: ['日常开支'],
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } })
}

function renderWithClient(ui: React.ReactElement) {
  const qc = makeQueryClient()
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('AccountTransactionEditForm — business tag integration', () => {
  beforeEach(() => {
    transactionApiMocks.useAccountsForType.mockReturnValue({
      data: ACCOUNTS_DATA,
      isLoading: false,
    })
    transactionApiMocks.useUpdateTransaction.mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
      isError: false,
    })
    transactionApiMocks.useDeleteTransaction.mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    })
    categoriesApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: { items: [] },
    })
  })

  it('uses the shared currency-amount control with account identifiers', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={BASE_TRANSACTION}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const form = screen.getByTestId('transaction-edit-form')
    const currencyAmountInput = form.querySelector('[data-currency-amount-input]')
    expect(currencyAmountInput).toHaveClass('h-16', 'rounded-[18px]')
    expect(screen.getByRole('textbox', { name: 'Amount' })).toHaveClass('text-[28px]')
    expect(
      currencyAmountInput?.querySelector('[data-currency-flag-variant="default"]')
    ).not.toBeNull()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox', { name: 'Currency' }))
    expect(screen.getByPlaceholderText('Type a currency / country')).toBeInTheDocument()
    expect(screen.getByText('Your currency')).toBeInTheDocument()
    expect(screen.getByText('Popular currencies')).toBeInTheDocument()
    expect(screen.getByText('All currencies')).toBeInTheDocument()

    const commandList = document.querySelector<HTMLElement>('[data-currency-command-list]')!
    expect(commandList).toHaveClass('overflow-y-auto', 'touch-pan-y', 'overscroll-contain')
    const documentWheelListener = vi.fn()
    document.addEventListener('wheel', documentWheelListener)
    fireEvent.wheel(commandList, { deltaY: 120 })
    document.removeEventListener('wheel', documentWheelListener)
    expect(documentWheelListener).not.toHaveBeenCalled()
  })

  it('renders the selected category as a compact parent chip with a secondary child row', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    categoriesApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: {
        items: [
          {
            id: 'cat-dining',
            name: 'Dining',
            type: 'expense',
            parent_id: null,
            full_path: 'Dining',
            depth: 0,
            is_leaf: false,
            is_budgetable: true,
          },
          {
            id: 'cat-restaurants',
            name: 'Restaurants',
            type: 'expense',
            parent_id: 'cat-dining',
            full_path: 'Dining / Restaurants',
            depth: 1,
            is_leaf: true,
            is_budgetable: true,
          },
        ],
      },
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={{ ...BASE_TRANSACTION, category_id: 'cat-restaurants' }}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Dining' })).toHaveClass('rounded-full')
    expect(screen.getByRole('button', { name: 'Dining' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Restaurants' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
  })

  it('switches to the compact from-to account row for transfers', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={BASE_TRANSACTION}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const user = userEvent.setup()
    await user.click(screen.getByRole('tab', { name: 'Transfer' }))

    expect(screen.getByRole('combobox', { name: 'From' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'To' })).toBeInTheDocument()
    expect(
      screen.queryByRole('switch', { name: /include in monthly income\/expense/i })
    ).not.toBeInTheDocument()
  })

  it('renders tag selector with API-driven options', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={BASE_TRANSACTION}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    // The tag select should show the API-driven options
    const tagTrigger = screen.getByRole('combobox', { name: /ledger tag/i })
    expect(tagTrigger).toBeInTheDocument()
  })

  it('pre-selects the existing transaction tag when it matches API options', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={{ ...BASE_TRANSACTION, tags: ['日常开支'] }}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    // Legacy Chinese tag on the row resolves to its long English label option
    const tagTrigger = screen.getByRole('combobox', { name: /ledger tag/i })
    expect(tagTrigger).toHaveTextContent('Daily Expenses')
  })

  it('falls back to BUSINESS_TAG_FALLBACK when API returns empty tags', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={BASE_TRANSACTION}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const tagTrigger = screen.getByRole('combobox', { name: /ledger tag/i })
    expect(tagTrigger).toBeInTheDocument()
  })

  it('submits the monthly income/expense exclusion flag', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const mutateAsync = vi.fn().mockResolvedValue({
      success: true,
      transaction: {
        ...BASE_TRANSACTION,
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        exclude_from_ei: true,
      },
      message: '',
    })
    transactionApiMocks.useUpdateTransaction.mockReturnValue({
      mutateAsync,
      isPending: false,
      isError: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={{
          ...BASE_TRANSACTION,
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          exclude_from_ei: false,
        }}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const switchControl = screen.getByRole('switch', {
      name: /include in monthly income\/expense/i,
    })
    expect(switchControl).toHaveAttribute('aria-checked', 'true')

    fireEvent.click(switchControl)
    expect(switchControl).toHaveAttribute('aria-checked', 'false')

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'tx-1',
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        exclude_from_ei: true,
      })
    )
  })

  it('submits a changed transaction currency', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const mutateAsync = vi.fn().mockResolvedValue({
      success: true,
      transaction: {
        ...BASE_TRANSACTION,
        currency: 'USD',
      },
      message: '',
    })
    transactionApiMocks.useUpdateTransaction.mockReturnValue({
      mutateAsync,
      isPending: false,
      isError: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={BASE_TRANSACTION}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox', { name: /currency/i }))
    await user.click(await screen.findByRole('option', { name: 'USD' }))
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'tx-1',
        currency: 'USD',
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        entry_kind: null,
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        original_amount: 150,
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        original_currency: 'USD',
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        settled_amount: null,
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        executed_fx_rate: null,
      })
    )
  })

  it('preserves subscription entry kind when changing original currency', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const mutateAsync = vi.fn().mockResolvedValue({
      success: true,
      transaction: {
        ...BASE_TRANSACTION,
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        entry_kind: 'subscription_charge',
        currency: 'USD',
      },
      message: '',
    })
    transactionApiMocks.useUpdateTransaction.mockReturnValue({
      mutateAsync,
      isPending: false,
      isError: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={{
          ...BASE_TRANSACTION,
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          entry_kind: 'subscription_charge',
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          subscription_id: 'sub-1',
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          subscription_name: 'Shadowrocket',
        }}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox', { name: /currency/i }))
    await user.click(await screen.findByRole('option', { name: 'USD' }))
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'tx-1',
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        entry_kind: 'subscription_charge',
        // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
        original_currency: 'USD',
      })
    )
  })

  it('edits the original money fields for an existing foreign purchase', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { AccountTransactionEditForm } = await import('./AccountTransactionEditForm')
    renderWithClient(
      <AccountTransactionEditForm
        transaction={{
          ...BASE_TRANSACTION,
          amount: 675.1,
          currency: 'HKD',
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          original_amount: 86.51,
          // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
          original_currency: 'USD',
        }}
        onCancel={vi.fn()}
        onSaved={vi.fn()}
      />
    )

    expect(screen.getByRole('combobox', { name: /currency/i })).toHaveTextContent('USD')
    expect(screen.getByDisplayValue('86.51')).toBeInTheDocument()
  })
})
