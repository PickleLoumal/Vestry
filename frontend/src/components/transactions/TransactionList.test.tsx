import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import { DEFAULT_ICON_APPEARANCE, saveIconAppearance } from '@/components/icons/iconAppearance'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// ─── Hoisted mocks ────────────────────────────────────────────────────────────

const transactionApiMocks = vi.hoisted(() => ({
  useTransactionsList: vi.fn(),
  useTransactionSummary: vi.fn(),
}))

const chargeCountsApiMocks = vi.hoisted(() => ({ read: vi.fn() }))
vi.mock('@/shared/api/generated/endpoints/transactions/transactions', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/shared/api/generated/endpoints/transactions/transactions')>(),
  readSubscriptionChargeCountsTransactionsSubscriptionChargeCountsGet: chargeCountsApiMocks.read,
}))

const businessTagsMocks = vi.hoisted(() => ({
  useTransactionBusinessTags: vi.fn(),
}))

const accountsApiMocks = vi.hoisted(() => ({
  useListAccountsAccountsGet: vi.fn(),
}))

const categoriesMocks = vi.hoisted(() => ({
  useCategories: vi.fn(),
}))

const profileTimezoneMocks = vi.hoisted(() => ({
  useProfileTimezone: vi.fn(() => 'Asia/Hong_Kong'),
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

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/shared/api/generated/endpoints/accounts/accounts')>(),
  useListAccountsAccountsGet: accountsApiMocks.useListAccountsAccountsGet,
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: categoriesMocks.useCategories,
}))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: profileTimezoneMocks.useProfileTimezone,
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', isLoading: false }),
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

const EMPTY_SUMMARY = { income: 0, expense: 0, balance: 0, entries: 0, flow_buckets: [] }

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

const CATEGORIES_PAYLOAD = {
  items: [
    {
      id: 'cat-food',
      name: 'Food',
      type: 'expense',
      full_path: 'Food',
      depth: 0,
      is_leaf: false,
      sort_order: 0,
    },
    {
      id: 'cat-coffee',
      name: 'Coffee',
      type: 'expense',
      parent_id: 'cat-food',
      full_path: 'Food / Coffee',
      depth: 1,
      is_leaf: true,
      sort_order: 1,
    },
    {
      id: 'cat-tea',
      name: 'Tea',
      type: 'expense',
      parent_id: 'cat-food',
      full_path: 'Food / Tea',
      depth: 1,
      is_leaf: true,
      sort_order: 2,
    },
  ],
  total: 2,
}

describe('TransactionList — date range and business tag filters', () => {
  beforeEach(() => {
    profileTimezoneMocks.useProfileTimezone.mockReturnValue('Asia/Hong_Kong')
    accountsApiMocks.useListAccountsAccountsGet.mockReturnValue({ data: { data: [] } })
    categoriesMocks.useCategories.mockReturnValue({
      data: CATEGORIES_PAYLOAD,
      isLoading: false,
    })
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

  afterEach(() => {
    vi.useRealTimers()
  })

  it('updates both timeline category marks from the shared category record', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({ data: BUSINESS_TAGS_PAYLOAD, isLoading: false })
    saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' }, overrides: {} })
    try {
      const categoryResult = (color: string) => ({
        data: { items: CATEGORIES_PAYLOAD.items.map((item) => item.id === 'cat-coffee'
          ? { ...item, icon_key: 'vestry:travel', color } : item) },
        isLoading: false,
      })
      categoriesMocks.useCategories.mockReturnValue(categoryResult('#123456'))
      transactionApiMocks.useTransactionsList.mockReturnValue({
        data: { ...EMPTY_LIST, total: 1, transactions: [{
          id: 'timeline-category', type: 'expense', amount: 68, currency: 'HKD',
          amount_base: 68, reporting_currency: 'HKD', source_account: 'Cash', destination_account: '',
          description: 'Coffee', date: '2026-10-18', category_id: 'cat-coffee',
          category_path: 'Old group / Old label', category_icon_key: 'vestry:food',
        }] },
        isPending: false, isError: false,
      })
      const { TransactionList } = await import('./TransactionList')
      const client = makeQueryClient()
      const content = <QueryClientProvider client={client}><TransactionList categoryIds={[]} /></QueryClientProvider>
      const { container, rerender } = render(content)
      const assertColor = (color: string) => {
        for (const selector of ['[data-transaction-category-mark]', '[data-transaction-category-pill]']) {
          const icon = container.querySelector<SVGElement>(`${selector} svg`)
          expect(icon).toHaveAttribute('data-vestry-icon', 'travel')
          expect(icon?.style.color).toBe(color)
        }
      }
      assertColor('rgb(18, 52, 86)')
      categoriesMocks.useCategories.mockReturnValue(categoryResult('#654321'))
      // The query hook is mocked; a fresh equivalent filter value rerenders the memoized list.
      rerender(<QueryClientProvider client={client}><TransactionList categoryIds={[]} /></QueryClientProvider>)
      assertColor('rgb(101, 67, 33)')
    } finally {
      act(() => saveIconAppearance({ defaults: null, overrides: {} }))
    }
  })

  it('uses linked budget dates for both the journal and current summary and can leave that range', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const { TransactionList } = await import('./TransactionList')
    const onDateRangeChange = vi.fn()
    renderWithClient(
      <TransactionList
        categoryIds={['cat-food']}
        dateRange={{ start: '2026-10-01', end: '2026-10-16' }}
        onDateRangeChange={onDateRangeChange}
      />
    )
    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({
        categoryId: ['cat-food'],
        startDate: '2026-10-01',
        endDate: '2026-10-16',
        page: 1,
      })
    )
    expect(transactionApiMocks.useTransactionSummary).toHaveBeenCalledWith(
      expect.objectContaining({
        categoryId: ['cat-food'],
        startDate: '2026-10-01',
        endDate: '2026-10-16',
      })
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'MTD' }))
    expect(onDateRangeChange).toHaveBeenCalledWith(undefined)
  })

  it('filters the list and both summary periods by account and clears with All', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    accountsApiMocks.useListAccountsAccountsGet.mockReturnValue({
      data: { data: [{ id: 'acc-visa', name: 'Visa Gold' }] },
    })
    const user = userEvent.setup()
    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    await user.click(screen.getByRole('button', { name: 'Filter', exact: true }))
    await user.click(screen.getByRole('button', { name: /^Account/ }))
    await user.click(screen.getByRole('button', { name: 'Visa Gold', exact: true }))
    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({ accountId: 'acc-visa', page: 1 })
    )
    for (const [params] of transactionApiMocks.useTransactionSummary.mock.calls.slice(-2)) {
      expect(params.accountId).toBe('acc-visa')
    }
    await user.click(screen.getByRole('button', { name: 'All', exact: true }))
    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({ accountId: undefined })
    )
  })

  it('uses one shared trend timeline across all summary cards', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    transactionApiMocks.useTransactionSummary.mockReturnValue({
      data: {
        income: 80,
        expense: 125,
        balance: -45,
        entries: 3,
        currency: 'HKD',
        flow_buckets: [
          { period: '2026-07-01', income: 0, expense: 25, entries: 1 },
          { period: '2026-07-02', income: 80, expense: 100, entries: 2 },
        ],
      },
      isPending: false,
      isError: false,
      error: undefined,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    expect(
      screen.getByRole('img', { name: 'Expenses trend for selected period' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: 'Income trend for selected period' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: 'Balance trend for selected period' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: 'Entries trend for selected period' })
    ).toBeInTheDocument()
    expect(screen.queryByText(/vs prior/i)).not.toBeInTheDocument()
  }, 10_000)

  it('uses the saved profile timezone for preset query boundaries', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-20T01:00:00Z'))
    profileTimezoneMocks.useProfileTimezone.mockReturnValue('America/New_York')
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)

    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({
        startDate: '2026-07-01',
        endDate: '2026-07-19',
      })
    )
  })

  it('renders simplified date presets and a Tag · Category cascade filter', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()

    expect(screen.getByRole('button', { name: '3M' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '6M' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '30d' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'MTD' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'YTD' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'MTD' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /Custom date range:/ })).toBeInTheDocument()

    const summary = screen.getByRole('region', { name: 'Transaction summary' })
    expect(summary).toHaveClass('grid', 'xl:grid-cols-4')
    expect(within(summary).getByText('Expenses')).toBeInTheDocument()
    expect(within(summary).getByText('Income')).toBeInTheDocument()
    expect(within(summary).getByText('Balance')).toBeInTheDocument()
    expect(within(summary).getByText('Entries')).toBeInTheDocument()
    expect(summary.querySelectorAll('[data-transaction-summary-card]')).toHaveLength(4)
    expect(summary.querySelector('[data-transaction-summary-card="expense"]')).toHaveClass(
      'rounded-[18px]'
    )

    const filterTrigger = screen.getByRole('button', { name: /^Filter$/ })
    expect(filterTrigger).toHaveAttribute('aria-label', 'Filter')
    expect(filterTrigger).toHaveAttribute('title', 'Filter')
    await user.click(filterTrigger)

    expect(screen.getByRole('button', { name: /^Tag/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Category/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Tag/ }))
    expect(screen.getByRole('button', { name: '未分类' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Unexpected Expenses' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Category/ }))
    await user.click(screen.getByRole('button', { name: /^Expense/ }))
    // Category type precedes the parent/child hierarchy.
    expect(screen.getByRole('button', { name: /^Food/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Coffee' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Food/ }))
    expect(screen.getByRole('button', { name: 'Coffee' })).toBeInTheDocument()
  })

  it('does not render __untagged__ as a visible dropdown label', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Tag/ }))

    expect(screen.queryByText('__untagged__')).not.toBeInTheDocument()
  })

  it('falls back to BUSINESS_TAG_FALLBACK options when API returns empty', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Tag/ }))

    expect(screen.getByRole('button', { name: 'All' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Unexpected Expenses' })).toBeInTheDocument()
  })

  it('shows All and untagged options while API is loading', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: undefined,
      isLoading: true,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()

    expect(screen.getByRole('button', { name: /^Filter$/ })).toHaveAttribute('aria-label', 'Filter')
    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Tag/ }))
    expect(screen.getByRole('button', { name: '未分类' })).toBeInTheDocument()
  })

  it('toggles a parent and multiple child categories without closing the cascade', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Category/ }))
    await user.click(screen.getByRole('button', { name: /^Expense/ }))
    await user.click(screen.getByRole('button', { name: /^Food/ }))
    await user.click(screen.getAllByRole('button', { name: 'Food' }).at(-1)!)
    await user.click(screen.getByRole('button', { name: 'Coffee' }))
    await user.click(screen.getByRole('button', { name: 'Tea' }))

    expect(screen.getByRole('button', { name: 'Coffee' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Tea' })).toHaveAttribute('aria-pressed', 'true')
    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({ categoryId: ['cat-food', 'cat-coffee', 'cat-tea'] })
    )
  })

  it('toggles multiple tags with OR filter params and keeps the popover open', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Tag/ }))
    await user.click(screen.getByRole('button', { name: 'Fixed Expenses' }))
    await user.click(screen.getByRole('button', { name: 'Daily Expenses' }))

    expect(screen.getByRole('button', { name: 'Fixed Expenses' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Daily Expenses' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(transactionApiMocks.useTransactionsList).toHaveBeenLastCalledWith(
      expect.objectContaining({ tag: ['Fixed Expenses', 'Daily Expenses'] })
    )
  })

  it('shows the filtered empty state when filters match no rows', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(
      <TransactionList activeTags={['Fixed Expenses']} categoryIds={['cat-coffee']} />
    )

    expect(screen.getByRole('status')).toHaveAttribute('data-filtered-empty')
    expect(screen.getByText('No transactions matching the filters')).toBeInTheDocument()
    expect(screen.queryByText('No activity in this period.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add transaction' })).not.toBeInTheDocument()
  })

  it('selects root-level category leaves without a third cascade', async () => {
    categoriesMocks.useCategories.mockReturnValue({
      data: {
        items: [
          {
            id: 'cat-salary',
            name: 'Salary',
            type: 'income',
            full_path: 'Salary',
            depth: 0,
            is_leaf: true,
            sort_order: 0,
          },
        ],
        total: 1,
      },
      isLoading: false,
    })
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })
    const onCategoryIdsChange = vi.fn()

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList onCategoryIdsChange={onCategoryIdsChange} />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /^Filter$/ }))
    await user.click(screen.getByRole('button', { name: /^Category/ }))
    await user.click(screen.getByRole('button', { name: /^Income/ }))
    await user.click(screen.getByRole('button', { name: 'Salary' }))

    expect(onCategoryIdsChange).toHaveBeenCalledWith(['cat-salary'])
  })

  it('opens the shared two-month date picker from the custom calendar tab', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { TransactionList } = await import('./TransactionList')
    renderWithClient(<TransactionList />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /Custom date range:/ }))

    expect(screen.getByRole('heading', { name: 'Set date range' })).toBeInTheDocument()
    const calendar = screen.getByTestId('transaction-date-range-calendar')
    expect(calendar).toBeInTheDocument()
    expect((screen.getByLabelText('From') as HTMLInputElement).value).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect((screen.getByLabelText('To') as HTMLInputElement).value).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    const startKey = (screen.getByLabelText('From') as HTMLInputElement).value
    const [year, month, day] = startKey.split('-').map(Number)
    const extendedEnd = new Date(year, month - 1, day + 9)
    const endKey = `${extendedEnd.getFullYear()}-${String(extendedEnd.getMonth() + 1).padStart(2, '0')}-${String(extendedEnd.getDate()).padStart(2, '0')}`
    await user.clear(screen.getByLabelText('To'))
    await user.type(screen.getByLabelText('To'), endKey)
    expect(calendar.querySelector('button[data-range-start="true"]')).toBeInTheDocument()
    expect(calendar.querySelector('button[data-range-middle="true"]')).toBeInTheDocument()
    expect(calendar.querySelector('button[data-range-end="true"]')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Apply range' }))
    expect(screen.getByRole('button', { name: /Custom date range:/ })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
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
      data: {
        income: 0,
        expense: 49,
        balance: -49,
        entries: 1,
        currency: 'HKD',
        flow_buckets: [],
      },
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
    expect(container.querySelector('[data-card-thumbnail]')).not.toBeNull()
  })
})

describe('TransactionCard — reporting currency display', () => {
  it.each([
    ['installment_charge', 'charge'],
    ['adjustment', 'fee'],
  ])(
    'renders %s progress as a ring and fraction without parentheses',
    async (entryKind, installmentKind) => {
      const { TransactionCard } = await import('./TransactionCard')

      const { container } = renderWithClient(
        <TransactionCard
          transaction={{
            id: 'tx-installment',
            type: 'expense',
            amount: 1200,
            currency: 'HKD',
            amount_base: 1200,
            reporting_currency: 'HKD',
            description: 'Kyoto/2026',
            installment_kind: installmentKind as 'charge' | 'fee',
            installment_payment_number: 5,
            installment_payments_total: 6,
            date: '2026-07-16',
            source_account: 'Visa Gold',
            source_account_id: 'acc-1',
            destination_account: '',
            destination_account_id: null,
            entry_kind: entryKind,
            tags: [],
          }}
        />
      )

      expect(screen.getByText('Kyoto/2026')).toBeInTheDocument()
      expect(screen.getByText('5/6')).toBeInTheDocument()
      expect(screen.queryByText('(5/6)')).not.toBeInTheDocument()
      expect(screen.getByLabelText('Installment progress: 5 of 6')).toBeInTheDocument()
      expect(
        container.querySelector('[data-installment-progress] svg circle:nth-of-type(2)')
      ).toHaveAttribute('stroke-linecap', 'round')
    }
  )

  it('does not infer installment progress from a description without source metadata', async () => {
    const { TransactionCard } = await import('./TransactionCard')

    renderWithClient(
      <TransactionCard
        transaction={{
          id: 'tx-installment-malformed',
          type: 'expense',
          amount: 1200,
          currency: 'HKD',
          amount_base: 1200,
          reporting_currency: 'HKD',
          description: 'Installment: Kyoto/2026 (5/6)',
          date: '2026-07-16',
          source_account: 'Visa Gold',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          entry_kind: 'installment_charge',
          tags: [],
        }}
      />
    )

    expect(screen.getByText('Installment: Kyoto/2026 (5/6)')).toBeInTheDocument()
    expect(screen.queryByLabelText(/Installment progress:/)).not.toBeInTheDocument()
  })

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
    expect(screen.queryByLabelText('1,000.00 HKD')).not.toBeInTheDocument()
    await userEvent.setup().hover(screen.getByLabelText('Original amount in HKD'))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('1,000.00 HKD')
    expect(screen.queryByText('Original')).not.toBeInTheDocument()
    expect(
      container.querySelector('[data-currency-flag][data-currency-flag-variant="small"]')
    ).toHaveClass('size-3')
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
    expect(screen.getByText('#Daily Expenses').closest('[data-transaction-meta]')).toHaveClass(
      'vestry-type-small'
    )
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
    const year = new Date().getFullYear()
    chargeCountsApiMocks.read.mockResolvedValue({
      start_date: `${year}-01-01`, transaction_limit: 500, counts: { 'sub-1': 2 },
    })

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
    expect(await screen.findByLabelText('2 recurring charges this year')).toBeInTheDocument()
    expect(chargeCountsApiMocks.read).toHaveBeenLastCalledWith(
      { start_date: `${year}-01-01`, transaction_limit: 500 },
      { signal: expect.any(AbortSignal) }
    )
  })
})
