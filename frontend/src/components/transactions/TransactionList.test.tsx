import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// ─── Hoisted mocks ────────────────────────────────────────────────────────────

const transactionApiMocks = vi.hoisted(() => ({
  useTransactionsList: vi.fn(),
  useTransactionSummary: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

const accountsApiMocks = vi.hoisted(() => ({
  useListAccountsAccountsGet: vi.fn(),
}))

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    useTransactionsList: transactionApiMocks.useTransactionsList,
    useTransactionSummary: transactionApiMocks.useTransactionSummary,
  }
})

vi.mock('./useTransactionBusinessTags', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./useTransactionBusinessTags')>()
  return {
    ...actual,
    useTransactionBusinessTags: businessTagsMocks.useTransactionBusinessTags,
  }
})

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  useListAccountsAccountsGet: accountsApiMocks.useListAccountsAccountsGet,
}))

// ─── Fixtures ─────────────────────────────────────────────────────────────────

const BUSINESS_TAGS_PAYLOAD = {
  tags: [
    { tag: '固定支出', count: 10 },
    { tag: '日常开支', count: 25 },
    { tag: '意外支出', count: 3 },
  ],
  total_transactions_with_business_tag: 38,
}

const EMPTY_SUMMARY = { income: 0, expense: 0, balance: 0, entries: 0 }

const EMPTY_LIST = { transactions: [], total: 0, page: 1, limit: 50 }

// ─── Helpers ──────────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } })
}

function renderWithClient(ui: React.ReactElement) {
  const qc = makeQueryClient()
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('TransactionList — tag filter tabs', () => {
  beforeEach(() => {
    accountsApiMocks.useListAccountsAccountsGet.mockReturnValue({ data: { data: [] } })
    transactionApiMocks.useTransactionsList.mockReturnValue({
      data: EMPTY_LIST,
      isPending: false,
      isError: false,
      refetch: vi.fn(),
    })
    transactionApiMocks.useTransactionSummary.mockReturnValue({
      data: EMPTY_SUMMARY,
      isPending: false,
      isError: false,
      error: undefined,
    })
  })

  it('renders All and untagged sentinel tabs alongside API-driven business tags', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    // Static tabs
    expect(screen.getByRole('tab', { name: 'All' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '未分类' })).toBeInTheDocument()

    // API-driven business tags (Chinese seed tags normalize to the long English labels)
    expect(screen.getByRole('tab', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Unexpected Expenses' })).toBeInTheDocument()
  })

  it('does not render __untagged__ as a visible tab label', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    // The sentinel value should not appear as visible text
    expect(screen.queryByText('__untagged__')).not.toBeInTheDocument()
  })

  it('falls back to BUSINESS_TAG_FALLBACK tabs when API returns empty', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    expect(screen.getByRole('tab', { name: 'All' })).toBeInTheDocument()
    // Fallback tags should appear
    expect(screen.getByRole('tab', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Unexpected Expenses' })).toBeInTheDocument()
  })

  it('shows All and untagged tabs while API is loading (undefined data)', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: undefined,
      isLoading: true,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    expect(screen.getByRole('tab', { name: 'All' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '未分类' })).toBeInTheDocument()
  })

  it('TAG_FILTER_UNTAGGED export matches backend sentinel', async () => {
    const { TAG_FILTER_UNTAGGED } = await import('./TransactionList')
    expect(TAG_FILTER_UNTAGGED).toBe('__untagged__')
  })

  it('uses shared MoneyParts and account pill displays across the journal', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
    })
    accountsApiMocks.useListAccountsAccountsGet.mockReturnValue({
      data: {
        data: [
          {
            id: 'acc-1',
            name: 'HSBC Visa',
            type: 'asset',
            currency_code: 'HKD',
            current_balance: 1000,
            include_net_worth: true,
            card_network: 'visa',
            card_last4: '3197',
          },
        ],
      },
    })
    transactionApiMocks.useTransactionsList.mockReturnValue({
      data: {
        transactions: [
          {
            id: 'tx-money-parts',
            type: 'expense',
            amount: 49,
            currency: 'HKD',
            amount_base: 49,
            reporting_currency: 'HKD',
            description: 'Dinner',
            date: '2026-07-15',
            source_account: 'HSBC',
            source_account_id: 'acc-1',
            destination_account: '',
            destination_account_id: null,
            tags: [],
          },
        ],
        total: 1,
        page: 1,
        limit: 500,
      },
      isPending: false,
      isError: false,
      refetch: vi.fn(),
    })
    transactionApiMocks.useTransactionSummary.mockReturnValue({
      data: { income: 0, expense: 49, balance: -49, entries: 1, currency: 'HKD' },
      isPending: false,
      isError: false,
      error: undefined,
    })

    const { TransactionList } = await import('./TransactionList')
    const { container } = renderWithClient(<TransactionList />)

    expect(screen.getByLabelText('49.00 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('0.00 HKD')).toBeInTheDocument()
    expect(screen.getAllByLabelText('−49.00 HKD')).toHaveLength(3)
    expect(screen.getByText('HSBC Visa')).toBeInTheDocument()
    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
    expect(container.querySelector('[data-card-network="visa"]')).not.toBeNull()
  })
})

describe('TransactionCard — reporting currency display', () => {
  it('renders reporting-currency amount as primary and original transaction currency as secondary', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    const { container } = renderWithClient(
      <TransactionCard
        transaction={{
          id: 'tx-1',
          type: 'expense',
          amount: 1000,
          currency: 'HKD',
          amount_base: 128.21,
          reporting_currency: 'USD',
          original_amount: 1000,
          original_currency: 'HKD',
          description: 'Lunch',
          date: '2026-05-14',
          source_account: 'HSBC',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          tags: [],
        }}
      />
    )

    expect(screen.getByLabelText('−128.21 USD')).toBeInTheDocument()
    expect(screen.getByLabelText('1,000.00 HKD')).toBeInTheDocument()
    expect(screen.queryByText('Original')).not.toBeInTheDocument()
    expect(
      container.querySelector('[data-currency-flag][data-currency-flag-variant="small"]')
    ).toHaveClass('size-2.5')
    expect(screen.queryByText(/HK\$/)).not.toBeInTheDocument()
  })

  it('renders business tags in the transaction meta line', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    renderWithClient(
      <TransactionCard
        transaction={{
          id: 'tx-tags',
          type: 'expense',
          amount: 68,
          currency: 'HKD',
          amount_base: 68,
          reporting_currency: 'HKD',
          description: 'Coffee',
          date: '2026-05-14',
          source_account: 'HSBC',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          category_name: 'Dining',
          tags: ['Daily Expenses'],
        }}
      />
    )

    expect(screen.getByText('#Daily Expenses')).toBeInTheDocument()
  })

  it('renders both transfer accounts with shared account pills and last four digits', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    renderWithClient(
      <TransactionCard
        transaction={{
          id: 'tx-transfer',
          type: 'transfer',
          amount: 500,
          currency: 'HKD',
          amount_base: 500,
          reporting_currency: 'HKD',
          description: 'Card payment',
          date: '2026-05-14',
          source_account: 'HSBC Visa',
          source_account_id: 'acc-source',
          destination_account: 'DBS Mastercard',
          destination_account_id: 'acc-destination',
          tags: [],
        }}
        accountsById={
          new Map([
            ['acc-source', { name: 'HSBC Visa', card_network: 'visa', card_last4: '3197' }],
            [
              'acc-destination',
              { name: 'DBS Mastercard', card_network: 'mastercard', card_last4: '4821' },
            ],
          ])
        }
      />
    )

    expect(screen.getByText('•••• 3197')).toBeInTheDocument()
    expect(screen.getByText('•••• 4821')).toBeInTheDocument()
  })

  it('uses subscription icon metadata from the transaction response', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    const { container } = renderWithClient(
      <TransactionCard
        transaction={{
          id: 'tx-subscription',
          type: 'expense',
          amount: 20,
          currency: 'USD',
          amount_base: 156,
          reporting_currency: 'HKD',
          description: 'Subscription: Unknown vendor',
          date: '2026-05-14',
          source_account: 'HSBC',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          entry_kind: 'subscription_charge',
          subscription_id: 'sub-1',
          subscription_name: 'Golf Lab',
          subscription_icon_key: '6745569530',
          subscription_icon_url: 'https://cdn.example.test/golf-lab.png',
          tags: ['subscription'],
        }}
      />
    )

    const img = container.querySelector('img')
    expect(img).not.toBeNull()
    expect(img).toHaveAttribute('src', 'https://cdn.example.test/golf-lab.png')
  })
})
