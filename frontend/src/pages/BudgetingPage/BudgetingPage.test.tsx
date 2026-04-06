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

vi.mock('sonner', () => ({
  toast: {
    success: toastMocks.success,
    error: toastMocks.error,
  },
}))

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

describe('BudgetingPage', () => {
  const upsertMutateAsync = vi.fn()
  const deleteMutateAsync = vi.fn()

  beforeEach(() => {
    upsertMutateAsync.mockReset()
    deleteMutateAsync.mockReset()
    toastMocks.success.mockReset()
    toastMocks.error.mockReset()

    budgetsApiMocks.useListBudgetsBudgetsGet.mockReturnValue({
      data: {
        items: [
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
            scope_value: '固定',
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
            scope_value: '日常',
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
            scope_value: '意外',
            scope_ref_id: null,
            category_id: null,
          },
        ],
        total: 3,
      },
      isLoading: false,
      isError: false,
    })

    budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet.mockReturnValue({
      data: {
        period_type: 'month',
        period_value: '2026-04',
        items: [
          {
            id: 'cmp-fixed',
            category_name: '固定',
            amount: 3200,
            spent: 2800,
            remaining: 400,
            utilization_pct: 87.5,
            currency: 'HKD',
            scope_type: 'tag',
            scope_value: '固定',
            scope_ref_id: null,
            category_id: null,
          },
          {
            id: 'cmp-daily',
            category_name: '日常',
            amount: 4800,
            spent: 3500,
            remaining: 1300,
            utilization_pct: 72.92,
            currency: 'HKD',
            scope_type: 'tag',
            scope_value: '日常',
            scope_ref_id: null,
            category_id: null,
          },
          {
            id: 'cmp-unexpected',
            category_name: '意外',
            amount: 900,
            spent: 250,
            remaining: 650,
            utilization_pct: 27.78,
            currency: 'HKD',
            scope_type: 'tag',
            scope_value: '意外',
            scope_ref_id: null,
            category_id: null,
          },
        ],
        total_budget: 8900,
        total_spent: 6550,
        total_remaining: 2350,
        total_utilization_pct: 73.6,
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

  it('renders the budgeting workspace with editable monthly rows', async () => {
    await renderBudgetingPage()

    expect(screen.getByText('Budgeting')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Month' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Year' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save Monthly Budget' })).toBeInTheDocument()
    expect(screen.getByText('日常')).toBeInTheDocument()
    expect(screen.getByText('固定')).toBeInTheDocument()
    expect(screen.getByText('意外')).toBeInTheDocument()
  })

  it.each([
    { nextValue: '', label: 'cleared' },
    { nextValue: '0', label: 'set to zero' },
  ])('deletes an existing monthly budget row when it is $label', async ({ nextValue }) => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定')
    await user.clear(fixedInput)
    if (nextValue) {
      await user.type(fixedInput, nextValue)
    }

    await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).toHaveBeenCalledTimes(1)
    expect(deleteMutateAsync).toHaveBeenCalledWith({ budgetId: 'budget-fixed' })
  })

  it('does not queue operations when monthly rows are untouched', async () => {
    const { user } = await renderBudgetingPage()

    await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('No monthly budget changes to save.')
  })

  it('rejects negative monthly budget input without deleting or saving', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定')
    await user.clear(fixedInput)
    await user.type(fixedInput, '-10')

    await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

    expect(toastMocks.error).toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(upsertMutateAsync).not.toHaveBeenCalled()
  })

  it('rejects mixed-content monthly budget input without deleting or saving', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定')
    await user.clear(fixedInput)
    await user.type(fixedInput, '12abc')

    await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

    expect(toastMocks.error).toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(upsertMutateAsync).not.toHaveBeenCalled()
  })

  it.each(['-0', '-0.00', '-.0'])(
    'rejects negative-zero monthly budget input %s without deleting or saving',
    async (nextValue) => {
      const { user } = await renderBudgetingPage()

      const fixedInput = screen.getByLabelText('Monthly budget for 固定')
      await user.clear(fixedInput)
      await user.type(fixedInput, nextValue)

      await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

      expect(toastMocks.error).toHaveBeenCalled()
      expect(deleteMutateAsync).not.toHaveBeenCalled()
      expect(upsertMutateAsync).not.toHaveBeenCalled()
    }
  )

  it('renders zero instead of negative-zero currency strings for tiny rounded values', async () => {
    budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet.mockReturnValue({
      data: {
        data: {
          period_type: 'month',
          period_value: '2026-04',
          items: [
            {
              id: 'cmp-fixed',
              category_name: '固定',
              amount: 3200,
              spent: 3200.0001,
              remaining: -0.0001,
              utilization_pct: 100,
              currency: 'HKD',
              scope_type: 'tag',
              scope_value: '固定',
              scope_ref_id: null,
              category_id: null,
            },
            {
              id: 'cmp-daily',
              category_name: '日常',
              amount: 4800,
              spent: 4800,
              remaining: 0,
              utilization_pct: 100,
              currency: 'HKD',
              scope_type: 'tag',
              scope_value: '日常',
              scope_ref_id: null,
              category_id: null,
            },
            {
              id: 'cmp-unexpected',
              category_name: '意外',
              amount: 900,
              spent: 900,
              remaining: 0,
              utilization_pct: 100,
              currency: 'HKD',
              scope_type: 'tag',
              scope_value: '意外',
              scope_ref_id: null,
              category_id: null,
            },
          ],
          total_budget: 8900,
          total_spent: 8900.0001,
          total_remaining: -0.0001,
          total_utilization_pct: 100,
        },
        status: 200,
      },
      isLoading: false,
      isError: false,
    })

    await renderBudgetingPage()

    expect(screen.queryByText('-HK$0.00')).not.toBeInTheDocument()
    expect(screen.getAllByText('HK$0.00').length).toBeGreaterThan(0)
  })

  it('completes the monthly save success path for positive edits', async () => {
    const { user } = await renderBudgetingPage()

    const fixedInput = screen.getByLabelText('Monthly budget for 固定')
    await user.clear(fixedInput)
    await user.type(fixedInput, '3300')

    await user.click(screen.getByRole('button', { name: 'Save Monthly Budget' }))

    expect(upsertMutateAsync).toHaveBeenCalledTimes(1)
    expect(upsertMutateAsync).toHaveBeenCalledWith({
      data: expect.objectContaining({
        period_type: 'month',
        period_value: '2026-04',
        amount: 3300,
        scope_type: 'tag',
        scope_value: '固定',
      }),
    })
    expect(upsertMutateAsync).not.toHaveBeenCalledWith({
      data: expect.objectContaining({ scope_value: '日常' }),
    })
    expect(upsertMutateAsync).not.toHaveBeenCalledWith({
      data: expect.objectContaining({ scope_value: '意外' }),
    })
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('Monthly budgets saved.')
  })
})
