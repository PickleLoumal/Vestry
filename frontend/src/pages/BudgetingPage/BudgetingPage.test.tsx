import { SET_MONTHLY_BUDGET_CHAT_PREFILL } from '@/components/budgeting/MonthlyPaceCard'
import { budgetPeriodTransactionsQuery } from '@/components/budgeting/budgetPeriodTransactionsQuery'
import { toastIcons } from '@/components/ui/toast-icons'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { forecastFixture } from '@/test/fixtures/forecast'
import { spendingForecast } from '@/test/fixtures/spendingForecast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
vi.mock('@/components/budgeting/BudgetInsight', () => ({
  BudgetInsight: () => null,
}))
const budgetPlanMocks = vi.hoisted(() => ({
  useBudgetPlan: vi.fn(),
  useSaveBudgetPlan: vi.fn(),
  getBudgetPlan: vi.fn(),
  getBudgetPlanQueryKey: vi.fn((month: string, asOfDate?: string) => [
    '/budgets/plan',
    month,
    asOfDate,
  ]),
}))
const budgetsApiMocks = vi.hoisted(() => ({
  useListBudgetsBudgetsGet: vi.fn(),
  useBudgetComparisonBudgetsComparisonGet: vi.fn(),
  useDeleteBudgetBudgetsBudgetIdDelete: vi.fn(),
  useUpsertBudgetBudgetsPut: vi.fn(),
  getListBudgetsBudgetsGetQueryKey: vi.fn((params: unknown) => ['budgets', params]),
  getBudgetComparisonBudgetsComparisonGetQueryKey: vi.fn((params: unknown) => [
    'budget-comparison',
    params,
  ]),
}))
const businessTagsMocks = vi.hoisted(() => ({
  useBudgetBusinessTags: vi.fn(),
}))
const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))
vi.mock('@/shared/api/budgetPlan', () => ({
  useSpendingForecast: () => ({
    data: spendingForecast,
    isLoading: false,
    isError: false,
  }),
  getBudgetPlan: budgetPlanMocks.getBudgetPlan,
  getBudgetPlanQueryKey: budgetPlanMocks.getBudgetPlanQueryKey,
  useBudgetPlan: budgetPlanMocks.useBudgetPlan,
  useSaveBudgetPlan: budgetPlanMocks.useSaveBudgetPlan,
}))
vi.mock('recharts', async () => ({
  Curve: (await vi.importActual<typeof import('recharts')>('recharts')).Curve,
  getNiceTickValues: (await vi.importActual<typeof import('recharts')>('recharts'))
    .getNiceTickValues,
  Bar: ({
    children,
  }: {
    children?: ReactNode
  }) => <g>{children}</g>,
  BarChart: ({
    children,
  }: {
    children: ReactNode
  }) => <svg aria-hidden="true">{children}</svg>,
  CartesianGrid: () => null,
  Cell: () => null,
  ReferenceLine: () => null,
  ResponsiveContainer: ({
    children,
  }: {
    children: ReactNode
  }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({ data: { items: [] } }),
}))
vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD', isLoading: false }),
}))
vi.mock('@/shared/api/generated/endpoints/budgets/budgets', () => ({
  getBudgetComparisonBudgetsComparisonGetQueryKey:
    budgetsApiMocks.getBudgetComparisonBudgetsComparisonGetQueryKey,
  getListBudgetsBudgetsGetQueryKey: budgetsApiMocks.getListBudgetsBudgetsGetQueryKey,
  useBudgetComparisonBudgetsComparisonGet: budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet,
  useDeleteBudgetBudgetsBudgetIdDelete: budgetsApiMocks.useDeleteBudgetBudgetsBudgetIdDelete,
  useListBudgetsBudgetsGet: budgetsApiMocks.useListBudgetsBudgetsGet,
  useUpsertBudgetBudgetsPut: budgetsApiMocks.useUpsertBudgetBudgetsPut,
}))
vi.mock('./useBudgetBusinessTags', () => ({
  useBudgetBusinessTags: businessTagsMocks.useBudgetBusinessTags,
}))
vi.mock('sonner', () => ({
  toast: {
    success: toastMocks.success,
    error: toastMocks.error,
  },
}))
const PLAN_PAYLOAD = {
  availability: 'available' as const,
  unavailable_reason: null,
  issues: [],
  query_scope: {
    ledger_id: 'ledger-test',
    entity_scope: 'ledger:ledger-test',
    month: '2026-04',
    as_of: '2026-04-02',
    timezone: 'Asia/Hong_Kong',
    reporting_currency: 'HKD',
    category_grain: 'root_expense',
    respect_budget_exclusion: true,
  },
  scope_fingerprint: 'scope-test',
  source_revision: 'revision-test',
  ledger_id: 'ledger-test',
  timezone: 'Asia/Hong_Kong',
  month: '2026-04',
  source_type: 'template',
  effective_month: '2026-04',
  total_amount: 20000,
  currency: 'HKD',
  allocated_amount: 9000,
  tag_unallocated_amount: 0,
  tag_unallocated_pct: 0,
  tag_allocated_amount: 9000,
  unallocated_amount: 11000,
  spent: 3200,
  remaining: 16800,
  utilization_pct: 16,
  period_start: '2026-04-01',
  period_end: '2026-04-30',
  as_of_date: '2026-04-02',
  period_day_count: 30,
  elapsed_day_count: 1,
  remaining_day_count: 29,
  period_daily_budget_amount: 666.67,
  daily_budget_amount: 579.31,
  forecast: forecastFixture({
    pace_status: 'deficit',
    expected_amount: 666.67,
    expected_pct: 3.33,
    actual_pct: 16,
    delta_pct: 12.67,
    reserve_amount: 0,
    deficit_amount: 2533.33,
    projected_month_end_amount: 22000,
    projected_remaining_spend: 18800,
    headroom_ratio: 0.89,
    exhaustion_date: '2026-04-08',
    eta_status: 'runs_out_before_month_end',
    projection_method: 'historical',
    historical_risk_pct: 83.33,
    historical_risk_band: 'critical',
    health: 'critical',
    historical_sample_count: 5,
    historical_window_months: 6,
    historical_projected_p25_amount: 20500,
    historical_projected_p50_amount: 22000,
    historical_projected_p75_amount: 24000,
    historical_unavailable_reason: null,
  }),
  categories: [
    {
      category_id: 'cat-food',
      category_name: 'Food',
      allocated_amount: 5000,
      spent: 1200,
      remaining: 3800,
      utilization_pct: 24,
      allocation_pct: 25,
      period_daily_budget_amount: 166.67,
      daily_budget_amount: 131.03,
    },
    {
      category_id: 'cat-transport',
      category_name: 'Transport',
      allocated_amount: 4000,
      spent: 2000,
      remaining: 2000,
      utilization_pct: 50,
      allocation_pct: 20,
      period_daily_budget_amount: 133.33,
      daily_budget_amount: 68.97,
    },
  ],
  leaf_allocations: [],
  tags: [
    {
      tag: '固定支出',
      allocated_amount: 3200,
      spent: 2800,
      remaining: 400,
      utilization_pct: 87.5,
      allocation_pct: 16,
      period_daily_budget_amount: 106.67,
      daily_budget_amount: 13.79,
    },
    {
      tag: '日常开支',
      allocated_amount: 4800,
      spent: 900,
      remaining: 3900,
      utilization_pct: 18.75,
      allocation_pct: 24,
      period_daily_budget_amount: 160,
      daily_budget_amount: 134.48,
    },
    {
      tag: '意外支出',
      allocated_amount: 1000,
      spent: 0,
      remaining: 1000,
      utilization_pct: 0,
      allocation_pct: 5,
      period_daily_budget_amount: 33.33,
      daily_budget_amount: 34.48,
    },
  ],
}
for (const category of PLAN_PAYLOAD.categories)
  category.forecast = forecastFixture({ spent: category.spent })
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
  for (const category of PLAN_PAYLOAD.categories) {
    queryClient.setQueryData(
      budgetPeriodTransactionsQuery(PLAN_PAYLOAD as BudgetPlanResponse, category.category_id)
        .queryKey,
      {
        pages: [{ transactions: [], total: 0, page: 1, limit: 5 }],
        pageParams: [1],
      }
    )
  }
  render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <BudgetingPage />
      </QueryClientProvider>
    </MemoryRouter>
  )
  fireEvent.click(screen.getByRole('combobox', { name: 'Budget month' }))
  fireEvent.click(screen.getByRole('button', { name: 'April 2026' }))
  return {}
}
describe('BudgetingPage', () => {
  const savePlanMutateAsync = vi.fn()
  const upsertMutateAsync = vi.fn()
  const deleteMutateAsync = vi.fn()
  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({
        matches: true,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }))
    )
    savePlanMutateAsync.mockReset()
    upsertMutateAsync.mockReset()
    deleteMutateAsync.mockReset()
    toastMocks.success.mockReset()
    toastMocks.error.mockReset()
    budgetPlanMocks.useBudgetPlan.mockReturnValue({
      data: PLAN_PAYLOAD,
      isLoading: false,
      isError: false,
    })

    budgetPlanMocks.getBudgetPlan.mockResolvedValue(PLAN_PAYLOAD)
    budgetPlanMocks.useSaveBudgetPlan.mockReturnValue({
      mutateAsync: savePlanMutateAsync,
      isPending: false,
    })
    budgetsApiMocks.useListBudgetsBudgetsGet.mockReturnValue({
      data: { items: [], total: 0 },
    })
    budgetsApiMocks.useBudgetComparisonBudgetsComparisonGet.mockReturnValue({
      data: { items: [] },
    })
    budgetsApiMocks.useUpsertBudgetBudgetsPut.mockReturnValue({
      mutateAsync: upsertMutateAsync,
      isPending: false,
    })
    budgetsApiMocks.useDeleteBudgetBudgetsBudgetIdDelete.mockReturnValue({
      mutateAsync: deleteMutateAsync,
      isPending: false,
    })
    businessTagsMocks.useBudgetBusinessTags.mockReturnValue({
      data: {
        tags: [
          { tag: '固定支出', count: 10 },
          { tag: '日常开支', count: 25 },
          { tag: '意外支出', count: 3 },
        ],
        total_transactions_with_business_tag: 38,
      },
      isLoading: false,
      isError: false,
    })
  })
  it('omits the category allocation table and keeps forecast editing and business tags', async () => {
    await renderBudgetingPage()
    expect(screen.getByText('Global monthly budget')).toBeInTheDocument()
    expect(screen.getByLabelText('Global monthly budget (HKD)')).toHaveValue('20,000.00')
    expect(screen.getByLabelText('Global monthly budget (HKD)')).toHaveClass('text-left')
    const spentStat = screen.getByText('Spent', {
      selector: '.budget-pace-legend dt',
    }).parentElement
    expect(spentStat).not.toBeNull()
    expect(within(spentStat as HTMLElement).queryByText(/^budget$/i)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Monthly allocation for Fixed')).toHaveClass(
      'h-6',
      'w-32',
      'bg-transparent',
      'hover:bg-background',
      'focus:bg-background'
    )
    expect(screen.getByText('Budget month').closest('.rounded-\\[18px\\]')).toHaveClass(
      'border-foreground/[0.06]',
      'divide-foreground/[0.06]'
    )
    expect(screen.queryByRole('region', { name: 'Category allocations' })).not.toBeInTheDocument()
    expect(screen.queryByText('Category mix')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Monthly allocation for Food')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit budget for Food' })).toBeInTheDocument()
    expect(screen.getByText('Business tag allocations')).toBeInTheDocument()
    expect(screen.getByText('Fixed')).toBeInTheDocument()
    expect(screen.getByText('Daily')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Budget stats for Fixed' }))
    expect(screen.queryByText('Details')).not.toBeInTheDocument()
  })
  it.each([{ label: 'Fixed', collection: 'tags' as const, target: 3200 }])(
    'shows server statistics and keeps saved metrics while editing $label',
    async ({ label, collection }) => {
      const statistics = {
        months: ['2025-10', '2025-11', '2025-12', '2026-01', '2026-02', '2026-03'],
        mean_amount: 4100,
        three_month_average_amount: 4200,
        standard_deviation_amount: 820,
        coefficient_of_variation: 0.2,
        p75_amount: 5500,
        p90_amount: 6000,
        p95_amount: 6500,
        sample_month_count: 6,
        active_months: 5,
        zero_months: 1,
      }
      budgetPlanMocks.useBudgetPlan.mockReturnValue({
        data: {
          ...PLAN_PAYLOAD,
          [collection]: PLAN_PAYLOAD[collection].map((row, index) => ({
            ...row,
            allocation_stats: index === 0 ? statistics : null,
          })),
        },
        isLoading: false,
        isError: false,
      })
      await renderBudgetingPage()
      fireEvent.click(screen.getByRole('button', { name: `Budget stats for ${label}` }))
      const panel = screen.getByRole('dialog')
      const value = (name: string) =>
        within(panel).getByText(name).closest('div')?.querySelector('dd')
      expect(value('Window')).toHaveTextContent('6 mo')
      expect(value('Active')).toHaveTextContent('5 mo')
      expect(value('Zero')).toHaveTextContent('1 mo')
      expect(value('Mean')).toHaveTextContent('4,100HKD')
      expect(value('3 mo avg')).toHaveTextContent('4,200HKD')
      expect(value('SD')).toHaveTextContent('820HKD')
      expect(value('CV')).toHaveTextContent('20%')
      expect(value('P75 target')).toHaveTextContent('5,500HKD')
      expect(value('P90 reserve')).toHaveTextContent('6,000HKD')
      expect(value('P95 tail')).toHaveTextContent('6,500HKD')
      expect(within(panel).queryByText('Reserve hint')).not.toBeInTheDocument()
      expect(within(panel).queryByText('Buffer need')).not.toBeInTheDocument()
      expect(value('Target')).toHaveTextContent('3,200')
      expect(value('Spent')).not.toBeNull()
      expect(value('Remaining / day')).not.toBeNull()
      fireEvent.change(screen.getByLabelText(`Monthly allocation for ${label}`), {
        target: { value: '6200' },
      })
      expect(value('Target')).toHaveTextContent('3,200HKD')
      expect(value('P95 tail')).toHaveTextContent('6,500HKD')
      expect(value('Mean')).toHaveTextContent('4,100HKD')
    }
  )
  it('does not invent statistics when the response has none', async () => {
    await renderBudgetingPage()
    fireEvent.click(screen.getByRole('button', { name: 'Budget stats for Fixed' }))
    const panel = screen.getByRole('dialog')
    expect(within(panel).queryByText('P95 tail')).not.toBeInTheDocument()
    expect(within(panel).queryByText('Mean')).not.toBeInTheDocument()
    expect(within(panel).getByText('Spent')).toBeInTheDocument()
  })
  it('does not render a redundant no-plan banner above budget history', async () => {
    budgetPlanMocks.useBudgetPlan.mockReturnValue({
      data: {
        availability: 'unavailable',
        unavailable_reason: 'no_plan',
        issues: [],
      },
      isLoading: false,
      isError: false,
    })
    await renderBudgetingPage()
    expect(screen.queryByText('No budget plan for this month')).not.toBeInTheDocument()
    expect(
      screen.queryByText(
        'Enter a global monthly budget, then save it for this month or as a template.'
      )
    ).not.toBeInTheDocument()
    expect(screen.getByText('Spending trend')).toBeInTheDocument()
  })
  it('links Set for you to a new chat with the monthly budget prefill', async () => {
    await renderBudgetingPage()
    const aiLink = screen.getByRole('link', { name: 'Set for you' })
    expect(aiLink).toHaveAttribute(
      'href',
      `/chat?new=1&prefill=${encodeURIComponent(SET_MONTHLY_BUDGET_CHAT_PREFILL)}`
    )
  })
  it('renders monthly pace and KPI risk without a duplicate position summary', async () => {
    await renderBudgetingPage()
    expect(screen.getByText('Monthly pace')).toBeInTheDocument()
    expect(screen.getAllByLabelText('2,533.33 HKD')).toHaveLength(1)
    expect(screen.queryByText('Position')).not.toBeInTheDocument()
    expect(screen.queryByText('deficit')).not.toBeInTheDocument()
    expect(screen.getByText('12.7% over pace')).toBeInTheDocument()
    expect(
      screen.getByRole('figure', {
        name: /pace marker at 3 percent.*projected marker at 110 percent/i,
      })
    ).toBeInTheDocument()
    expect(screen.queryByText('Runs out around Apr 8')).not.toBeInTheDocument()
    expect(screen.getByText('Projected', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getAllByLabelText('22,000.00 HKD')).toHaveLength(2)
    expect(screen.queryByText('by month end')).not.toBeInTheDocument()
    expect(screen.getByText('Deficit')).toBeInTheDocument()
    expect(screen.queryByText('Likely range')).not.toBeInTheDocument()
    expect(screen.getByText('Daily available')).toBeInTheDocument()
    expect(screen.getByLabelText('579.31 HKD')).toBeInTheDocument()
    expect(screen.queryByText('/day')).not.toBeInTheDocument()
    expect(screen.getByText('0.89×')).toHaveClass('ml-auto', 'shrink-0', 'whitespace-nowrap')
    expect(screen.queryByText(/coverage|headroom/)).not.toBeInTheDocument()
    expect(screen.getByText('Run-out risk')).toBeInTheDocument()
    expect(screen.getByText('83.3%')).toBeInTheDocument()
    const healthStatus = screen.getByText('Off track').closest('[data-health-state]')
    expect(healthStatus).toHaveAttribute('data-health-state', 'offTrack')
    expect(healthStatus?.querySelector('svg')).toHaveAttribute('viewBox', '0 0 16 16')
  })
  it('shows actual overspend separately from the expected-pace deficit', async () => {
    budgetPlanMocks.useBudgetPlan.mockReturnValue({
      data: {
        ...PLAN_PAYLOAD,
        total_amount: 15000,
        spent: 16517.09,
        forecast: forecastFixture({
          ...PLAN_PAYLOAD.forecast,
          actual_pct: 110.1139333333,
          actual_ratio: 1.101139333333,
          expected_pct: 89.6802666667,
          expected_ratio: 0.896802666667,
          expected_amount: 13452.04,
          projected_month_end_amount: 19015.97,
          health: 'exhausted',
          overspend_amount: 1517.09,
          projected_ratio: 1.2677313333,
        }),
      },
      isLoading: false,
      isError: false,
    })
    await renderBudgetingPage()
    expect(screen.getByText('110.1%')).toBeInTheDocument()
    const overspend = screen.getByText('Over budget', { selector: 'dt' }).parentElement!
    expect(within(overspend).getByLabelText('1,517.09 HKD')).toBeInTheDocument()
    expect(
      screen.getByRole('figure', {
        name: /About 110 percent.*pace marker at 90 percent.*projected marker at 127 percent/i,
      })
    ).toBeInTheDocument()
  })
  it('hides historical probability when spending history is insufficient', async () => {
    budgetPlanMocks.useBudgetPlan.mockReturnValue({
      data: {
        ...PLAN_PAYLOAD,
        forecast: forecastFixture({
          ...PLAN_PAYLOAD.forecast,
          pace_status: 'reserve',
          delta_pct: -8,
          reserve_amount: 1600,
          deficit_amount: 0,
          historical_risk_pct: null,
          historical_risk_band: null,
          historical_sample_count: 2,
          historical_unavailable_reason: 'insufficient_history',
        }),
      },
      isLoading: false,
      isError: false,
    })
    await renderBudgetingPage()
    expect(screen.getByText('Reserved')).toBeInTheDocument()
    expect(screen.getAllByLabelText('1,600.00 HKD')).toHaveLength(1)
    expect(screen.queryByText('reserve')).not.toBeInTheDocument()
    expect(screen.getByText('8.0% under pace')).toBeInTheDocument()
    expect(
      screen.queryByText('Historical risk needs 3 months of spending history.')
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/run-out risk/)).not.toBeInTheDocument()
  })
  it('uses non-current month pace states without ETA or risk', async () => {
    budgetPlanMocks.useBudgetPlan.mockReturnValue({
      data: {
        ...PLAN_PAYLOAD,
        forecast: forecastFixture({
          ...PLAN_PAYLOAD.forecast,
          pace_status: 'past',
          exhaustion_date: null,
          eta_status: 'period_complete',
          historical_risk_pct: null,
          historical_risk_band: null,
          historical_unavailable_reason: 'not_current_month',
        }),
      },
      isLoading: false,
      isError: false,
    })
    await renderBudgetingPage()
    expect(screen.queryByText('Position')).not.toBeInTheDocument()
    expect(screen.queryByText('AI insight')).not.toBeInTheDocument()
    expect(screen.queryByText(/Runs out around/)).not.toBeInTheDocument()
    expect(screen.queryByText(/run-out risk/)).not.toBeInTheDocument()
  })
  it('surfaces the backend allocation rejection when saving the global plan', async () => {
    savePlanMutateAsync.mockRejectedValue(
      new Error('Category allocations cannot exceed the global monthly budget.')
    )
    await renderBudgetingPage()
    fireEvent.change(screen.getByLabelText('Global monthly budget (HKD)'), {
      target: { value: '1000' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    fireEvent.click(screen.getByRole('button', { name: 'This month' }))
    await waitFor(() =>
      expect(toastMocks.error).toHaveBeenCalledWith(
        'Category allocations cannot exceed the global monthly budget.'
      )
    )
    expect(savePlanMutateAsync).toHaveBeenCalledOnce()
  })
  it('groups the global budget while typing and applies currency precision on blur', async () => {
    await renderBudgetingPage()
    const input = screen.getByLabelText('Global monthly budget (HKD)')
    fireEvent.change(input, { target: { value: '25000.5' } })
    expect(input).toHaveValue('25,000.5')
    fireEvent.blur(input)
    expect(input).toHaveValue('25,000.50')
  })
  it('blocks a zero global budget before opening the save confirmation', async () => {
    await renderBudgetingPage()
    fireEvent.change(screen.getByLabelText('Global monthly budget (HKD)'), {
      target: { value: '0' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    expect(toastMocks.error).toHaveBeenCalledWith('Enter a valid positive global monthly budget.')
    expect(savePlanMutateAsync).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'This month' })).not.toBeInTheDocument()
  })
  it('saves the global category plan for only the selected month', async () => {
    savePlanMutateAsync.mockResolvedValue(PLAN_PAYLOAD)
    await renderBudgetingPage()
    fireEvent.click(screen.getByRole('button', { name: 'Edit budget for Food' }))
    fireEvent.change(screen.getByLabelText('Budget for Food'), {
      target: { value: '6000' },
    })
    expect(screen.getByRole('heading', { name: 'Edit Food budget' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'This month onward' })).toBeInTheDocument()
    expect(screen.queryByText(/one-month exception/i)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'This month' }))
    await waitFor(() => {
      expect(savePlanMutateAsync).toHaveBeenCalledWith({
        scope: 'this_month',
        month: '2026-04',
        total_amount: 20000,
        currency: 'HKD',
        allocations: [
          { category_id: 'cat-food', amount: 6000 },
          { category_id: 'cat-transport', amount: 4000 },
        ],
        tag_allocations: [
          { tag: '固定支出', amount: 3200 },
          { tag: '日常开支', amount: 4800 },
          { tag: '意外支出', amount: 1000 },
        ],
      })
    })
    expect(toastMocks.success).toHaveBeenCalledWith('Monthly budget saved.', {
      icon: toastIcons.save,
    })
  })
  it('edits the selected category from the forecast amount row and preserves other allocations', async () => {
    savePlanMutateAsync.mockResolvedValue(PLAN_PAYLOAD)
    await renderBudgetingPage()
    fireEvent.click(screen.getByRole('button', { name: /Transport.*used/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Edit budget for Transport' }))
    expect(screen.getByLabelText('Budget for Transport')).toHaveValue('4000')
    fireEvent.change(screen.getByLabelText('Budget for Transport'), {
      target: { value: '4500' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'This month onward' }))
    await waitFor(() => {
      expect(savePlanMutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          scope: 'from_month',
          month: '2026-04',
          allocations: [
            { category_id: 'cat-food', amount: 5000 },
            { category_id: 'cat-transport', amount: 4500 },
          ],
          tag_allocations: PLAN_PAYLOAD.tags.map((tag) => ({
            tag: tag.tag,
            amount: tag.allocated_amount,
          })),
        })
      )
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
  it('validates input, displays server allocation errors and discards edits on cancel', async () => {
    savePlanMutateAsync.mockRejectedValue(
      new Error('Category allocations cannot exceed the global monthly budget.')
    )
    await renderBudgetingPage()
    fireEvent.click(screen.getByRole('button', { name: 'Edit budget for Food' }))
    const input = screen.getByLabelText('Budget for Food')
    fireEvent.change(input, { target: { value: '-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'This month' }))
    expect(toastMocks.error).toHaveBeenCalledWith('Enter a valid non-negative allocation for Food.')
    fireEvent.change(input, { target: { value: '20000' } })
    fireEvent.click(screen.getByRole('button', { name: 'This month' }))
    await waitFor(() =>
      expect(toastMocks.error).toHaveBeenCalledWith(
        'Category allocations cannot exceed the global monthly budget.'
      )
    )
    expect(savePlanMutateAsync).toHaveBeenCalledOnce()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Edit budget for Food' }))
    expect(screen.getByLabelText('Budget for Food')).toHaveValue('5000')
  })
  it('saves edited tag allocations through the global plan', async () => {
    savePlanMutateAsync.mockResolvedValue(PLAN_PAYLOAD)
    await renderBudgetingPage()
    fireEvent.change(screen.getByLabelText('Monthly allocation for Fixed'), {
      target: { value: '3500' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    fireEvent.click(screen.getByRole('button', { name: 'This month' }))
    await waitFor(() => {
      expect(savePlanMutateAsync).toHaveBeenCalledWith({
        scope: 'this_month',
        month: '2026-04',
        total_amount: 20000,
        currency: 'HKD',
        allocations: [
          { category_id: 'cat-food', amount: 5000 },
          { category_id: 'cat-transport', amount: 4000 },
        ],
        tag_allocations: [
          { tag: '固定支出', amount: 3500 },
          { tag: '日常开支', amount: 4800 },
          { tag: '意外支出', amount: 1000 },
        ],
      })
    })
    expect(upsertMutateAsync).not.toHaveBeenCalled()
    expect(deleteMutateAsync).not.toHaveBeenCalled()
    expect(toastMocks.success).toHaveBeenCalledWith('Monthly budget saved.', {
      icon: toastIcons.save,
    })
  })
})
