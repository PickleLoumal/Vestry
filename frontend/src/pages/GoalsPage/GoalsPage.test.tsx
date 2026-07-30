import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { GoalsPage } from './index'

async function chooseAccount(
  user: ReturnType<typeof userEvent.setup>,
  label: string,
  accountName: string
) {
  await user.click(screen.getByRole('combobox', { name: label }))
  await user.click(screen.getByRole('button', { name: new RegExp(accountName, 'i') }))
}

const apiMocks = vi.hoisted(() => ({
  mutateCreate: vi.fn(),
  mutateEvaluate: vi.fn(),
  mutateStatus: vi.fn(),
  useAccountsForType: vi.fn(),
  useCreateSavingsGoal: vi.fn(),
  useEvaluateGoals: vi.fn(),
  useGoals: vi.fn(),
  useQuantDeepscan: vi.fn(),
  useUpdateGoalStatus: vi.fn(),
  resetCreate: vi.fn(),
}))

vi.mock('@/components/goals/api', () => ({
  useCreateSavingsGoal: apiMocks.useCreateSavingsGoal,
  useEvaluateGoals: apiMocks.useEvaluateGoals,
  useGoals: apiMocks.useGoals,
  useUpdateGoalStatus: apiMocks.useUpdateGoalStatus,
}))

vi.mock('@/components/transactions/api', () => ({
  useAccountsForType: apiMocks.useAccountsForType,
  useQuantDeepscan: apiMocks.useQuantDeepscan,
}))

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({
    currency: 'HKD',
    ledger: null,
    isLoading: false,
    isError: false,
  }),
}))

const quantReport = {
  metrics: {
    avg_monthly_income: 29597,
    avg_monthly_expense: 30270,
    avg_monthly_net_flow: -673,
    savings_rate_percent: -24.7,
    survival_runway: { months: 5.4 },
    burn_rate: { mean: 30270, median: 28800 },
    net_worth: {
      net_worth: 76587,
      total_assets: 76587,
      total_liabilities: 0,
      reporting_currency: 'HKD',
      financial_structure: {
        liquid_assets: 76587,
        liquidity_coverage: {
          state: 'available',
          months: 2.9,
          liquid_assets: 100_000,
          average_monthly_expense: 34_482.76,
          reason: null,
        },
        operational_net_worth: 76587,
        debt_quality_score: 100,
        mortgage_debt: 0,
        other_debt: 0,
        installment_commitments: 0,
      },
    },
    shock_case: { new_runway_months: 2.4 },
  },
}

function mockGoals(goals: unknown[]) {
  apiMocks.useGoals.mockReturnValue({
    data: {
      total: goals.length,
      goals,
    },
    isLoading: false,
  })
}

function renderGoalsPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <GoalsPage />
    </QueryClientProvider>
  )
}

describe('GoalsPage', () => {
  beforeEach(() => {
    apiMocks.useEvaluateGoals.mockReset()
    apiMocks.useGoals.mockReset()
    apiMocks.useAccountsForType.mockReset()
    apiMocks.useCreateSavingsGoal.mockReset()
    apiMocks.useQuantDeepscan.mockReset()
    apiMocks.useUpdateGoalStatus.mockReset()
    apiMocks.mutateEvaluate.mockReset()
    apiMocks.mutateCreate.mockReset()
    apiMocks.resetCreate.mockReset()
    apiMocks.mutateStatus.mockReset()
    apiMocks.useEvaluateGoals.mockReturnValue({
      mutate: apiMocks.mutateEvaluate,
      isPending: false,
    })
    apiMocks.useUpdateGoalStatus.mockReturnValue({
      mutate: apiMocks.mutateStatus,
      isPending: false,
    })
    apiMocks.useCreateSavingsGoal.mockReturnValue({
      mutate: apiMocks.mutateCreate,
      reset: apiMocks.resetCreate,
      isPending: false,
      error: null,
    })
    apiMocks.useAccountsForType.mockReturnValue({
      data: {
        source_accounts: [
          {
            id: 'account-source',
            name: 'HSBC savings',
            type: 'asset',
            currency_code: 'HKD',
            current_balance: 25_000,
          },
        ],
        destination_accounts: [],
      },
      isLoading: false,
      isError: false,
    })
    apiMocks.useQuantDeepscan.mockReturnValue({
      data: quantReport,
      isLoading: false,
    })
  })

  it('offers a retry when the Goal portfolio cannot be loaded', async () => {
    const refetch = vi.fn()
    apiMocks.useGoals.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      refetch,
    })
    renderGoalsPage()

    expect(screen.getByText('Goals could not be loaded.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(refetch).toHaveBeenCalledOnce()
  })

  it('renders quantified goals without a duplicate financial indicators panel', async () => {
    mockGoals([
      {
        id: 'goal-1',
        title: 'Keep runway above 5 months',
        status: 'active',
        priority: 'critical',
        scope_type: 'ledger',
        template_id: 'runway_cash_reserve',
        primary_metric: {
          metric_id: 'survival_runway.months',
          operator: 'gte',
          target_value: 5,
          unit: 'months',
        },
        guardrails: [
          {
            metric_id: 'savings_rate_percent',
            operator: 'gte',
            target_value: 20,
            unit: 'percent',
            enabled: true,
          },
        ],
        latest_snapshot: {
          status: 'on_track',
          health_score: 100,
          primary_metric_value: {
            metric_id: 'survival_runway.months',
            current_value: 5.4,
            target_value: 5,
            operator: 'gte',
          },
          blockers: [],
          guardrail_values: [
            {
              metric_id: 'savings_rate_percent',
              current_value: 22.5,
              target_value: 20,
              operator: 'gte',
              passed: true,
            },
          ],
          evaluated_at: '2026-06-06T00:00:00Z',
        },
        created_at: '2026-06-06T00:00:00Z',
        updated_at: '2026-06-06T00:00:00Z',
      },
    ])

    renderGoalsPage()

    expect(screen.getByRole('heading', { name: 'Goals' })).toBeInTheDocument()
    expect(screen.getAllByText('Keep runway above 5 months')[0]).toBeInTheDocument()
    expect(screen.queryByText('Financial indicators')).not.toBeInTheDocument()
    expect(screen.getAllByText('Net-burn runway')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Savings rate')[0]).toBeInTheDocument()
    expect(screen.getAllByText('5.4 months')[0]).toBeInTheDocument()
    expect(screen.getByText('On track')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /evaluate/i }))

    expect(apiMocks.mutateEvaluate).toHaveBeenCalledWith({ cash_flow_months: 12 })
  })

  it('counts and renders draft goals with current values', () => {
    mockGoals([
      {
        id: 'goal-draft',
        title: '流动资产 100K 积累里程碑',
        status: 'draft',
        priority: 'standard',
        scope_type: 'ledger',
        template_id: 'runway_cash_reserve',
        primary_metric: {
          metric_id: 'net_worth.financial_structure.liquid_assets',
          operator: 'gte',
          target_value: 100000,
          unit: 'HKD',
        },
        guardrails: [],
        latest_snapshot: null,
        created_at: '2026-06-06T00:00:00Z',
        updated_at: '2026-06-06T00:00:00Z',
      },
    ])

    renderGoalsPage()

    expect(screen.getAllByText('流动资产 100K 积累里程碑')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Liquid assets')[0]).toBeInTheDocument()
    expect(screen.getAllByLabelText('76,587 HKD')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Draft')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Not evaluated')[0]).toBeInTheDocument()
    const overview = screen.getByRole('region', { name: 'Goals overview' })
    expect(within(overview).getByText('Total goals')).toBeInTheDocument()
    expect(within(overview).getByText('1')).toBeInTheDocument()
    expect(screen.queryByText('No quantified goals yet.')).not.toBeInTheDocument()
  })

  it('renders an explicit quantified currency unit with MoneyParts instead of reporting currency', () => {
    mockGoals([
      {
        id: 'goal-usd',
        title: 'USD reserve',
        status: 'active',
        priority: 'standard',
        scope_type: 'ledger',
        template_id: 'liquidity_reserve',
        primary_metric: {
          metric_id: 'usd_reserve',
          operator: 'gte',
          target_value: 5000.125,
          unit: 'USD',
        },
        guardrails: [],
        latest_snapshot: {
          status: 'on_track',
          primary_metric_value: { metric_id: 'usd_reserve', current_value: 1234.567 },
          guardrail_values: [],
        },
        created_at: '2026-07-16T00:00:00Z',
        updated_at: '2026-07-16T00:00:00Z',
      },
    ])

    renderGoalsPage()

    expect(screen.getAllByLabelText('1,234.57 USD')).not.toHaveLength(0)
    expect(screen.getAllByLabelText('5,000.13 USD')).not.toHaveLength(0)
    expect(screen.queryByLabelText('1,234.57 HKD')).not.toBeInTheDocument()
  })

  it('resolves short goal metric ids from Quant deepscan fields', () => {
    mockGoals([
      {
        id: 'goal-liquidity',
        title: '重建3个月紧急备用金',
        status: 'draft',
        priority: 'critical',
        scope_type: 'ledger',
        template_id: 'runway_cash_reserve',
        primary_metric: {
          metric_id: 'liquidity_coverage_months',
          operator: 'gte',
          target_value: 3,
          unit: 'months',
          label: '零收入紧急覆盖月数',
        },
        guardrails: [
          {
            metric_id: 'monthly_expense',
            operator: 'lte',
            target_value: 20000,
            unit: 'HKD',
            label: '月度总支出',
            enabled: true,
          },
        ],
        latest_snapshot: null,
        created_at: '2026-06-06T00:00:00Z',
        updated_at: '2026-06-06T00:00:00Z',
      },
    ])

    renderGoalsPage()

    expect(screen.getAllByText('重建3个月紧急备用金')[0]).toBeInTheDocument()
    expect(screen.getAllByText('2.9 months')[0]).toBeInTheDocument()
    expect(screen.getByText('月度总支出')).toBeInTheDocument()
    expect(screen.getAllByLabelText('30,270 HKD')[0]).toBeInTheDocument()
  })

  it('updates goal lifecycle status from the page', async () => {
    mockGoals([
      {
        id: 'goal-draft',
        title: '流动资产 100K 积累里程碑',
        status: 'draft',
        priority: 'standard',
        scope_type: 'ledger',
        template_id: 'runway_cash_reserve',
        primary_metric: {
          metric_id: 'net_worth.financial_structure.liquid_assets',
          operator: 'gte',
          target_value: 100000,
          unit: 'HKD',
        },
        guardrails: [],
        latest_snapshot: null,
        created_at: '2026-06-06T00:00:00Z',
        updated_at: '2026-06-06T00:00:00Z',
      },
    ])

    renderGoalsPage()

    await userEvent.selectOptions(screen.getByLabelText('Status'), 'active')

    expect(apiMocks.mutateStatus).toHaveBeenCalledWith({
      goalId: 'goal-draft',
      status: 'active',
    })
  })

  it('renders a savings goal from its funding account balance', () => {
    mockGoals([
      {
        id: 'goal-travel',
        kind: 'savings',
        title: 'Japan trip',
        status: 'active',
        priority: 'aspirational',
        target_date: '2027-03-01',
        savings: {
          funding_mode: 'virtual',
          funding_account: {
            id: 'goal-account',
            name: 'Japan trip account',
            currency_code: 'HKD',
            is_virtual: true,
            current_balance: 12_500,
          },
          target_amount: 50_000,
          current_amount: 12_500,
          percentage: 25,
          funded: false,
          source_breakdown: [
            {
              source_id: 'source-row-hkd',
              account_id: 'account-source',
              account_name: 'HSBC savings',
              contributed_amount: 15_000,
              outstanding_amount: 12_500,
            },
          ],
        },
        created_at: '2026-07-16T00:00:00Z',
        updated_at: '2026-07-16T00:00:00Z',
      },
    ])

    renderGoalsPage()

    expect(screen.getAllByText('Japan trip')[0]).toBeInTheDocument()
    expect(screen.getAllByLabelText('12,500 HKD')[0]).toBeInTheDocument()
    expect(screen.getByText('Goal account')).toBeInTheDocument()
    expect(screen.getByText('Funding sources')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add funds' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Release funds' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Archive' })).toBeInTheDocument()
    expect(
      within(screen.getByLabelText('Status')).queryByRole('option', { name: 'Archived' })
    ).toBeNull()
    expect(
      screen.getByRole('progressbar', { name: 'Japan trip savings progress' })
    ).toHaveAttribute('aria-valuenow', '25')
  })

  it('creates a virtual savings goal with a real initial transfer', async () => {
    mockGoals([])
    const user = userEvent.setup()

    renderGoalsPage()

    await user.click(screen.getAllByRole('button', { name: 'New savings goal' })[0])
    await user.type(screen.getByLabelText('Goal name'), 'Emergency fund')
    await user.type(screen.getByLabelText('Initial contribution'), '5000')
    await chooseAccount(user, 'Transfer from', 'HSBC savings')
    await user.type(screen.getByLabelText('Target amount'), '60000')
    await user.click(screen.getByRole('button', { name: 'Create goal' }))

    expect(apiMocks.mutateCreate).toHaveBeenCalledWith(
      {
        kind: 'savings',
        title: 'Emergency fund',
        status: 'active',
        priority: 'standard',
        savings: {
          funding_mode: 'virtual',
          currency: 'HKD',
          target_amount: 60_000,
          initial_contribution: {
            source_account_id: 'account-source',
            amount: 5_000,
          },
        },
      },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
  })

  it('links a dedicated existing account without creating a transfer', async () => {
    mockGoals([])
    const user = userEvent.setup()

    renderGoalsPage()

    await user.click(screen.getAllByRole('button', { name: 'New savings goal' })[0])
    await user.type(screen.getByLabelText('Goal name'), 'Cash reserve')
    await user.click(screen.getByRole('button', { name: 'Where the money lives' }))
    await user.click(screen.getByRole('button', { name: 'Existing account' }))
    await chooseAccount(user, 'Dedicated account', 'HSBC savings')
    await user.click(screen.getByRole('button', { name: 'Create goal' }))

    expect(apiMocks.mutateCreate).toHaveBeenCalledWith(
      {
        kind: 'savings',
        title: 'Cash reserve',
        status: 'active',
        priority: 'standard',
        savings: {
          funding_mode: 'existing',
          existing_account_id: 'account-source',
        },
      },
      expect.objectContaining({ onSuccess: expect.any(Function) })
    )
  })

  it.each([
    ['JPY', '500000', 500000],
    ['KWD', '12.345', 12.345],
    ['CLF', '1.2345', 1.2345],
  ] as const)(
    'uses the linked account %s precision and exposes its target currency',
    async (currencyCode, input, expected) => {
      mockGoals([])
      apiMocks.useAccountsForType.mockReturnValue({
        data: {
          source_accounts: [
            {
              id: `account-${currencyCode}`,
              name: `${currencyCode} reserve`,
              type: 'asset',
              currency_code: currencyCode,
              current_balance: 25_000,
            },
          ],
          destination_accounts: [],
        },
        isLoading: false,
        isError: false,
        refetch: vi.fn(),
      })
      const user = userEvent.setup()
      renderGoalsPage()

      await user.click(screen.getAllByRole('button', { name: 'New savings goal' })[0])
      await user.type(screen.getByLabelText('Goal name'), `${currencyCode} reserve goal`)
      await user.click(screen.getByRole('button', { name: 'Where the money lives' }))
      await user.click(screen.getByRole('button', { name: 'Existing account' }))
      await chooseAccount(user, 'Dedicated account', `${currencyCode} reserve`)
      expect(
        screen.getByText(`Target currency follows ${currencyCode} reserve: ${currencyCode}.`)
      ).toBeInTheDocument()
      await user.type(screen.getByLabelText('Target amount'), input)
      await user.click(screen.getByRole('button', { name: 'Create goal' }))

      expect(apiMocks.mutateCreate).toHaveBeenCalledWith(
        expect.objectContaining({
          savings: {
            funding_mode: 'existing',
            existing_account_id: `account-${currencyCode}`,
            target_amount: expected,
          },
        }),
        expect.objectContaining({ onSuccess: expect.any(Function) })
      )
    }
  )
})
