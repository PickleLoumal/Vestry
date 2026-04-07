import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const budgetsApiMocks = vi.hoisted(() => ({
  useListBudgetsBudgetsGet: vi.fn(),
  useBudgetComparisonBudgetsComparisonGet: vi.fn(),
  useDeleteBudgetBudgetsBudgetIdDelete: vi.fn(),
  useUpsertBudgetBudgetsPut: vi.fn(),
}))

const categoriesApiMocks = vi.hoisted(() => ({
  useListCategoriesCategoriesGet: vi.fn(),
}))

const businessTagsMocks = vi.hoisted(() => ({
  useBudgetBusinessTags: vi.fn(),
}))

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))

vi.mock('@/shared/api/generated/endpoints/budgets/budgets', async () => {
  const actual = await vi.importActual<
    typeof import('@/shared/api/generated/endpoints/budgets/budgets')
  >('@/shared/api/generated/endpoints/budgets/budgets')

  return {
    ...actual,
    useListBudgetsBudgetsGet: budgetsApiMocks.useListBudgetsBudgetsGet,
    useBudgetComparisonBudgetsComparisonGet: budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet,
    useDeleteBudgetBudgetsBudgetIdDelete: budgetsApiMocks.useDeleteBudgetBudgetsBudgetIdDelete,
    useUpsertBudgetBudgetsPut: budgetsApiMocks.useUpsertBudgetBudgetsPut,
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

vi.mock('./useBudgetBusinessTags', () => ({
  useBudgetBusinessTags: businessTagsMocks.useBudgetBusinessTags,
}))

vi.mock('sonner', () => ({
  toast: {
    success: toastMocks.success,
    error: toastMocks.error,
  },
}))

// ─── Fixtures ─────────────────────────────────────────────────────────────────

const TAG_LIST_ITEMS = [
  {
    id: 'budget-fixed',
    period_type: 'month',
    period_value: '2026-04',
    amount: 3200,
    currency: 'HKD',
    budget_amount_original: 3200,
    budget_currency_original: 'HKD',
    comparison_amount_base: 3200,
    comparison_currency: 'HKD',
    comparison_policy: 'fixed_at_create',
    scope_type: 'tag',
    scope_value: '固定支出',
    scope_ref_id: null,
    category_id: null,
  },
  {
    id: 'budget-daily',
    period_type: 'month',
    period_value: '2026-04',
    amount: 4800,
    currency: 'HKD',
    budget_amount_original: 4800,
    budget_currency_original: 'HKD',
    comparison_amount_base: 4800,
    comparison_currency: 'HKD',
    comparison_policy: 'fixed_at_create',
    scope_type: 'tag',
    scope_value: '日常开支',
    scope_ref_id: null,
    category_id: null,
  },
  {
    id: 'budget-unexpected',
    period_type: 'month',
    period_value: '2026-04',
    amount: 900,
    currency: 'HKD',
    budget_amount_original: 900,
    budget_currency_original: 'HKD',
    comparison_amount_base: 900,
    comparison_currency: 'HKD',
    comparison_policy: 'fixed_at_create',
    scope_type: 'tag',
    scope_value: '意外支出',
    scope_ref_id: null,
    category_id: null,
  },
]

const TAG_COMPARISON_PAYLOAD = {
  period_type: 'month',
  period_value: '2026-04',
  items: [
    {
      id: 'cmp-fixed',
      category_name: '固定支出',
      amount: 3200,
      spent: 2800,
      remaining: 400,
      utilization_pct: 87.5,
      currency: 'HKD',
      scope_type: 'tag',
      scope_value: '固定支出',
      scope_ref_id: null,
      category_id: null,
    },
    {
      id: 'cmp-daily',
      category_name: '日常开支',
      amount: 4800,
      spent: 3500,
      remaining: 1300,
      utilization_pct: 72.92,
      currency: 'HKD',
      scope_type: 'tag',
      scope_value: '日常开支',
      scope_ref_id: null,
      category_id: null,
    },
    {
      id: 'cmp-unexpected',
      category_name: '意外支出',
      amount: 900,
      spent: 250,
      remaining: 650,
      utilization_pct: 27.78,
      currency: 'HKD',
      scope_type: 'tag',
      scope_value: '意外支出',
      scope_ref_id: null,
      category_id: null,
    },
  ],
  total_budget: 8900,
  total_spent: 6550,
  total_remaining: 2350,
  total_utilization_pct: 73.6,
}

const CATEGORY_LIST_ITEMS = [
  {
    id: 'budget-cat-food',
    period_type: 'month',
    period_value: '2026-04',
    amount: 5000,
    currency: 'HKD',
    budget_amount_original: 5000,
    budget_currency_original: 'HKD',
    comparison_amount_base: 5000,
    comparison_currency: 'HKD',
    comparison_policy: 'fixed_at_create',
    scope_type: 'category',
    scope_value: null,
    scope_ref_id: 'cat-food',
    category_id: 'cat-food',
  },
]

const CATEGORY_COMPARISON_PAYLOAD = {
  period_type: 'month',
  period_value: '2026-04',
  items: [
    {
      id: 'cmp-cat-food',
      category_name: 'Food',
      amount: 5000,
      spent: 3200,
      remaining: 1800,
      utilization_pct: 64,
      currency: 'HKD',
      scope_type: 'category',
      scope_value: null,
      scope_ref_id: 'cat-food',
      category_id: 'cat-food',
    },
  ],
  total_budget: 5000,
  total_spent: 3200,
  total_remaining: 1800,
  total_utilization_pct: 64,
}

const BUDGETABLE_CATEGORIES = [
  {
    id: 'cat-food',
    name: 'Food',
    type: 'expense',
    parent_id: null,
    full_path: 'Food',
    depth: 0,
    is_leaf: false,
    is_budgetable: true,
  },
  {
    id: 'cat-transport',
    name: 'Transport',
    type: 'expense',
    parent_id: null,
    full_path: 'Transport',
    depth: 0,
    is_leaf: false,
    is_budgetable: true,
  },
]

// ─── Helpers ──────────────────────────────────────────────────────────────────

function buildQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
}

async function renderBudgetingPage() {
  const { BudgetingPage } = await import('./index')
  const queryClient = buildQueryClient()
  const user = userEvent.setup()

  render(
    <QueryClientProvider client={queryClient}>
      <BudgetingPage />
    </QueryClientProvider>
  )

  return { user }
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('BudgetingPage', () => {
  const upsertMutateAsync = vi.fn()
  const deleteMutateAsync = vi.fn()

  beforeEach(() => {
    upsertMutateAsync.mockReset()
    deleteMutateAsync.mockReset()
    toastMocks.success.mockReset()
    toastMocks.error.mockReset()

    // List budgets: keyed by scope_family param
    budgetsApiMocks.useListBudgetsBudgetsGet.mockImplementation((params: { scope_family?: string }) => {
      if (params?.scope_family === 'category') {
        return {
          data: { items: CATEGORY_LIST_ITEMS, total: 1 },
          isLoading: false,
          isError: false,
        }
      }
      // tag (default)
      return {
        data: { items: TAG_LIST_ITEMS, total: 3 },
        isLoading: false,
        isError: false,
      }
    })

    // Comparison: keyed by scope_family param
    budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet.mockImplementation(
      (params: { scope_family?: string }) => {
        if (params?.scope_family === 'category') {
          return {
            data: CATEGORY_COMPARISON_PAYLOAD,
            isLoading: false,
            isError: false,
          }
        }
        // tag (default)
        return {
          data: TAG_COMPARISON_PAYLOAD,
          isLoading: false,
          isError: false,
        }
      }
    )

    categoriesApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: { items: BUDGETABLE_CATEGORIES },
      isLoading: false,
      isError: false,
    })

    businessTagsMocks.useBudgetBusinessTags.mockReturnValue({
      data: {
        tags: [
          { tag: '固定支出', count: 5 },
          { tag: '日常开支', count: 8 },
          { tag: '意外支出', count: 2 },
        ],
        total_transactions_with_business_tag: 15,
      },
      isLoading: false,
      isError: false,
    })

    budgetsApiMocks.useUpsertBudgetBudgetsPut.mockReturnValue({
      mutateAsync: upsertMutateAsync,
      isPending: false,
    })

    budgetsApiMocks.useDeleteBudgetBudgetsBudgetIdDelete.mockReturnValue({
      mutateAsync: deleteMutateAsync,
      isPending: false,
    })
  })

  it('renders the budgeting workspace with both sections', async () => {
    await renderBudgetingPage()

    expect(screen.getByText('Budgeting')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Month' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Year' })).toBeInTheDocument()
    // Tag section heading
    expect(screen.getByText('Business Tag Budgets')).toBeInTheDocument()
    // Category section heading
    expect(screen.getByText('Root Category Budgets')).toBeInTheDocument()
    // Tag rows
    expect(screen.getByText('日常开支')).toBeInTheDocument()
    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(screen.getByText('意外支出')).toBeInTheDocument()
    // Category rows
    expect(screen.getByText('Food')).toBeInTheDocument()
    expect(screen.getByText('Transport')).toBeInTheDocument()
  })

  it('renders save buttons for both sections in month tab', async () => {
    await renderBudgetingPage()

    expect(screen.getByRole('button', { name: 'Save Tag Budgets' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save Category Budgets' })).toBeInTheDocument()
  })

  it.each([
    { nextValue: '', label: 'cleared' },
    { nextValue: '0', label: 'set to zero' },
  ])('deletes an existing tag monthly budget row when it is $label', async ({ nextValue }) => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定支出')
    await user.clear(fixedInput)
    if (nextValue) {
      await user.type(fixedInput, nextValue)
    }

    await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).toHaveBeenCalledTimes(1)
    expect(deleteMutateAsync).toHaveBeenCalledWith({ budgetId: 'budget-fixed' })
  })

  it('does not queue operations when tag monthly rows are untouched', async () => {
    const { user } = await renderBudgetingPage()

    await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('No monthly budget changes to save.')
  })

  it('rejects negative monthly tag budget input without deleting or saving', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定支出')
    await user.clear(fixedInput)
    await user.type(fixedInput, '-10')

    await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

    expect(toastMocks.error).toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(upsertMutateAsync).not.toHaveBeenCalled()
  })

  it('rejects mixed-content monthly tag budget input without deleting or saving', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定支出')
    await user.clear(fixedInput)
    await user.type(fixedInput, '12abc')

    await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

    expect(toastMocks.error).toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(upsertMutateAsync).not.toHaveBeenCalled()
  })

  it.each(['-0', '-0.00', '-.0'])(
    'rejects negative-zero monthly tag budget input %s without deleting or saving',
    async (nextValue) => {
      const { user } = await renderBudgetingPage()

      const fixedInput = screen.getByLabelText('Monthly budget for 固定支出')
      await user.clear(fixedInput)
      await user.type(fixedInput, nextValue)

      await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

      expect(toastMocks.error).toHaveBeenCalled()
      expect(deleteMutateAsync).not.toHaveBeenCalled()
      expect(upsertMutateAsync).not.toHaveBeenCalled()
    }
  )

  it('completes the monthly tag save success path for positive edits', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定支出')
    await user.clear(fixedInput)
    await user.type(fixedInput, '3300')

    await user.click(screen.getByRole('button', { name: 'Save Tag Budgets' }))

    expect(upsertMutateAsync).toHaveBeenCalledTimes(1)
    expect(upsertMutateAsync).toHaveBeenCalledWith({
      data: expect.objectContaining({
        period_type: 'month',
        period_value: '2026-04',
        amount: 3300,
        scope_type: 'tag',
        scope_value: '固定支出',
      }),
    })
    expect(upsertMutateAsync).not.toHaveBeenCalledWith({
      data: expect.objectContaining({ scope_value: '日常开支' }),
    })
    expect(upsertMutateAsync).not.toHaveBeenCalledWith({
      data: expect.objectContaining({ scope_value: '意外支出' }),
    })
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('Monthly budgets saved.')
  })

  it('saves a category budget with scope_type category and scope_ref_id', async () => {
    const { user } = await renderBudgetingPage()

    const foodInput = screen.getByLabelText('Monthly budget for Food')
    await user.clear(foodInput)
    await user.type(foodInput, '6000')

    await user.click(screen.getByRole('button', { name: 'Save Category Budgets' }))

    expect(upsertMutateAsync).toHaveBeenCalledTimes(1)
    expect(upsertMutateAsync).toHaveBeenCalledWith({
      data: expect.objectContaining({
        period_type: 'month',
        period_value: '2026-04',
        amount: 6000,
        scope_type: 'category',
        scope_ref_id: 'cat-food',
        category_id: 'cat-food',
      }),
    })
    expect(toastMocks.success).toHaveBeenCalledWith('Monthly category budgets saved.')
  })

  it('does not queue operations when category monthly rows are untouched', async () => {
    const { user } = await renderBudgetingPage()

    await user.click(screen.getByRole('button', { name: 'Save Category Budgets' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('No monthly category budget changes to save.')
  })

  it('deletes an existing category budget when cleared', async () => {
    const { user } = await renderBudgetingPage()

    const foodInput = screen.getByLabelText('Monthly budget for Food')
    await user.clear(foodInput)

    await user.click(screen.getByRole('button', { name: 'Save Category Budgets' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).toHaveBeenCalledTimes(1)
    expect(deleteMutateAsync).toHaveBeenCalledWith({ budgetId: 'budget-cat-food' })
  })

  it('shows empty state when no budgetable categories exist', async () => {
    categoriesApiMocks.useListCategoriesCategoriesGet.mockReturnValue({
      data: { items: [] },
      isLoading: false,
      isError: false,
    })

    await renderBudgetingPage()

    expect(screen.getByText(/No budgetable root expense categories found/)).toBeInTheDocument()
  })

  it('renders zero instead of negative-zero currency strings for tiny rounded tag values', async () => {
    budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet.mockImplementation(
      (params: { scope_family?: string }) => {
        if (params?.scope_family === 'category') {
          return {
            data: CATEGORY_COMPARISON_PAYLOAD,
            isLoading: false,
            isError: false,
          }
        }
        return {
          data: {
            period_type: 'month',
            period_value: '2026-04',
            items: [
              {
                id: 'cmp-fixed',
                category_name: '固定支出',
                amount: 3200,
                spent: 3200.0001,
                remaining: -0.0001,
                utilization_pct: 100,
                currency: 'HKD',
                scope_type: 'tag',
                scope_value: '固定支出',
                scope_ref_id: null,
                category_id: null,
              },
              {
                id: 'cmp-daily',
                category_name: '日常开支',
                amount: 4800,
                spent: 4800,
                remaining: 0,
                utilization_pct: 100,
                currency: 'HKD',
                scope_type: 'tag',
                scope_value: '日常开支',
                scope_ref_id: null,
                category_id: null,
              },
              {
                id: 'cmp-unexpected',
                category_name: '意外支出',
                amount: 900,
                spent: 900,
                remaining: 0,
                utilization_pct: 100,
                currency: 'HKD',
                scope_type: 'tag',
                scope_value: '意外支出',
                scope_ref_id: null,
                category_id: null,
              },
            ],
            total_budget: 8900,
            total_spent: 8900.0001,
            total_remaining: -0.0001,
            total_utilization_pct: 100,
          },
          isLoading: false,
          isError: false,
        }
      }
    )

    await renderBudgetingPage()

    expect(screen.queryByText('-HK$0.00')).not.toBeInTheDocument()
    expect(screen.getAllByText('HK$0.00').length).toBeGreaterThan(0)
  })

  it('uses fallback tag labels when business tags API returns empty', async () => {
    businessTagsMocks.useBudgetBusinessTags.mockReturnValue({
      data: { tags: [], total_transactions_with_business_tag: 0 },
      isLoading: false,
      isError: false,
    })

    await renderBudgetingPage()

    expect(screen.getByText('固定支出')).toBeInTheDocument()
    expect(screen.getByText('日常开支')).toBeInTheDocument()
    expect(screen.getByText('意外支出')).toBeInTheDocument()
  })
})
