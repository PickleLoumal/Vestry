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
})

describe('TransactionCard — reporting currency display', () => {
  it('renders reporting-currency amount as primary and original transaction currency as secondary', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    renderWithClient(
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

    expect(screen.getByText(/US\$128\.21/)).toBeInTheDocument()
    expect(screen.getByText(/Original HK\$1,000\.00/)).toBeInTheDocument()
    expect(screen.queryByText(/^-HK\$1,000\.00$/)).not.toBeInTheDocument()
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
