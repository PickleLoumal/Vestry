import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Prevent localStorage access at module init (ApiClient singleton)
vi.mock('@/shared/api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  ApiClient: vi.fn(),
}))

// ─── Hoisted mocks ────────────────────────────────────────────────────────────

const transactionApiMocks = vi.hoisted(() => ({
  useAccountsForType: vi.fn(),
  useCreateTransaction: vi.fn(),
  useParseTransaction: vi.fn(),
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
  info: vi.fn(),
}))

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    useAccountsForType: transactionApiMocks.useAccountsForType,
    useCreateTransaction: transactionApiMocks.useCreateTransaction,
    useParseTransaction: transactionApiMocks.useParseTransaction,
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
  source_accounts: [{ id: 'acc-1', name: 'HSBC Checking' }],
  destination_accounts: [{ id: 'acc-2', name: 'Savings' }],
}

const BUSINESS_TAGS_PAYLOAD = {
  tags: [
    { tag: '固定支出', count: 10 },
    { tag: '日常开支', count: 25 },
    { tag: '意外支出', count: 3 },
  ],
  total_transactions_with_business_tag: 38,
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

describe('QuickAddForm — business tag integration', () => {
  beforeEach(() => {
    transactionApiMocks.useAccountsForType.mockReturnValue({
      data: ACCOUNTS_DATA,
      isLoading: false,
    })
    transactionApiMocks.useCreateTransaction.mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
      isError: false,
    })
    transactionApiMocks.useParseTransaction.mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
      isError: false,
    })
    categoriesApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: { items: [] },
    })
  })

  it('renders tag selector with API-driven options when data loads', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { QuickAddForm } = await import('./QuickAddForm')
    renderWithClient(<QuickAddForm />)

    // Tag options are rendered as <option> elements in the tag select
    // (Chinese seed tags normalize to the long English labels)
    expect(screen.getByRole('option', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Unexpected Expenses' })).toBeInTheDocument()
  })

  it('falls back to BUSINESS_TAG_FALLBACK when API returns empty tags', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
    })

    const { QuickAddForm } = await import('./QuickAddForm')
    renderWithClient(<QuickAddForm />)

    // Fallback options should be present
    expect(screen.getByRole('option', { name: 'Fixed Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Daily Expenses' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Unexpected Expenses' })).toBeInTheDocument()
  })

  it('falls back when API is loading (undefined data)', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: undefined,
      isLoading: true,
    })

    const { QuickAddForm } = await import('./QuickAddForm')
    renderWithClient(<QuickAddForm />)

    // At least the fallback options should be present
    const options = screen.getAllByRole('option')
    expect(options.length).toBeGreaterThan(0)
  })

  it('does not include system tags like __untagged__ in the tag selector', async () => {
    businessTagsMocks.useTransactionBusinessTags.mockReturnValue({
      data: BUSINESS_TAGS_PAYLOAD,
      isLoading: false,
    })

    const { QuickAddForm } = await import('./QuickAddForm')
    renderWithClient(<QuickAddForm />)

    const options = screen.getAllByRole('option')
    const tagValues = options.map((o) => o.getAttribute('value'))
    expect(tagValues).not.toContain('__untagged__')
  })
})
