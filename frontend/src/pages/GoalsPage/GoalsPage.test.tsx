import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { GoalsPage } from './index'

const apiMocks = vi.hoisted(() => ({
  mutateEvaluate: vi.fn(),
  mutateStatus: vi.fn(),
  useEvaluateGoals: vi.fn(),
  useGoals: vi.fn(),
  useQuantDeepscan: vi.fn(),
  useUpdateGoalStatus: vi.fn(),
}))

vi.mock('@/components/goals/api', () => ({
  useEvaluateGoals: apiMocks.useEvaluateGoals,
  useGoals: apiMocks.useGoals,
  useUpdateGoalStatus: apiMocks.useUpdateGoalStatus,
}))

vi.mock('@/components/transactions/api', () => ({
  useQuantDeepscan: apiMocks.useQuantDeepscan,
}))

const quantReport = {
  metrics: {
    avg_monthly_income: 29597,
    avg_monthly_expense: 30270,
    avg_monthly_net_flow: -673,
    savings_rate: -24.7,
    survival_runway: { months: 5.4 },
    burn_rate: { mean: 30270, median: 28800 },
    net_worth: {
      net_worth: 76587,
      total_assets: 76587,
      total_liabilities: 0,
      reporting_currency: 'HKD',
      financial_structure: {
        liquid_assets: 76587,
        liquidity_coverage_months: 2.9,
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

describe('GoalsPage', () => {
  beforeEach(() => {
    apiMocks.useEvaluateGoals.mockReset()
    apiMocks.useGoals.mockReset()
    apiMocks.useQuantDeepscan.mockReset()
    apiMocks.useUpdateGoalStatus.mockReset()
    apiMocks.mutateEvaluate.mockReset()
    apiMocks.mutateStatus.mockReset()
    apiMocks.useEvaluateGoals.mockReturnValue({
      mutate: apiMocks.mutateEvaluate,
      isPending: false,
    })
    apiMocks.useUpdateGoalStatus.mockReturnValue({
      mutate: apiMocks.mutateStatus,
      isPending: false,
    })
    apiMocks.useQuantDeepscan.mockReturnValue({
      data: quantReport,
      isLoading: false,
    })
  })

  it('renders quantified goals with live financial indicators', async () => {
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
            metric_id: 'savings_rate',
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
              metric_id: 'savings_rate',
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

    render(<GoalsPage />)

    expect(screen.getByRole('heading', { name: 'Goals' })).toBeInTheDocument()
    expect(screen.getAllByText('Keep runway above 5 months')[0]).toBeInTheDocument()
    expect(screen.getByText('Financial indicators')).toBeInTheDocument()
    expect(screen.getAllByText('Net-burn runway')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Savings rate')[0]).toBeInTheDocument()
    expect(screen.getAllByText('5.4 mo')[0]).toBeInTheDocument()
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

    render(<GoalsPage />)

    expect(screen.getAllByText('流动资产 100K 积累里程碑')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Liquid assets')[0]).toBeInTheDocument()
    expect(screen.getAllByText('HK$76,587')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Draft')[0]).toBeInTheDocument()
    expect(screen.getAllByText('Not evaluated')[0]).toBeInTheDocument()
    const overview = screen.getByRole('region', { name: 'Goals overview' })
    expect(within(overview).getByText('Total goals')).toBeInTheDocument()
    expect(within(overview).getByText('1')).toBeInTheDocument()
    expect(screen.queryByText('No quantified goals yet.')).not.toBeInTheDocument()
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

    render(<GoalsPage />)

    expect(screen.getAllByText('重建3个月紧急备用金')[0]).toBeInTheDocument()
    expect(screen.getAllByText('2.9 mo')[0]).toBeInTheDocument()
    expect(screen.getByText('月度总支出')).toBeInTheDocument()
    expect(screen.getAllByText('HK$30,270')[0]).toBeInTheDocument()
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

    render(<GoalsPage />)

    await userEvent.selectOptions(screen.getByLabelText('Status'), 'active')

    expect(apiMocks.mutateStatus).toHaveBeenCalledWith({
      goalId: 'goal-draft',
      status: 'active',
    })
  })
})
