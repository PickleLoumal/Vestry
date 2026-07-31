import type { Goal } from '@/components/goals/api'
import { aggregateSavingsGoalKpi } from '@/components/goals/savingsTotals'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { ExpenseKpiToolbarPanel, OverviewKpiRow, buildExpenseKpiBlock } from './OverviewKpiRow'

const BUDGET_PLAN: BudgetPlanResponse = {
  availability: 'available',
  unavailable_reason: null,
  issues: [],
  query_scope: {
    ledger_id: 'ledger-test',
    month: '2026-01',
    as_of: '2026-01-02',
    timezone: 'Asia/Hong_Kong',
    reporting_currency: 'HKD',
    category_grain: 'root_expense',
    respect_budget_exclusion: true,
  },
  scope_fingerprint: 'scope-test',
  source_revision: 'revision-test',
  ledger_id: 'ledger-test',
  timezone: 'Asia/Hong_Kong',
  month: '2026-01',
  source_type: 'override',
  effective_month: '2026-01',
  total_amount: 3000,
  currency: 'HKD',
  allocated_amount: 3000,
  tag_allocated_amount: 0,
  unallocated_amount: 0,
  spent: 100,
  remaining: 2900,
  utilization_pct: 3.33,
  period_start: '2026-01-01',
  period_end: '2026-01-10',
  as_of_date: '2026-01-02',
  period_day_count: 10,
  elapsed_day_count: 1,
  remaining_day_count: 9,
  period_daily_budget_amount: 300,
  daily_budget_amount: 322.22,
  pace: {
    status: 'reserve',
    expected_amount: 300,
    expected_pct: 10,
    actual_pct: 3.33,
    delta_pct: -6.67,
    reserve_amount: 200,
    deficit_amount: 0,
    expected_basis: 'planned',
    historical_blend_weight: 0,
    projected_month_end_amount: 500,
    projected_remaining_spend: 400,
    headroom_ratio: 7.25,
    eta_date: null,
    eta_status: 'lasts_until_month_end',
    eta_basis: 'current_rate',
    projection_method: 'current_rate',
    historical_risk_pct: null,
    historical_risk_band: null,
    historical_sample_count: 0,
    historical_expected_sample_count: 0,
    historical_expected_required_sample_count: 3,
    historical_required_sample_count: 5,
    historical_effective_sample_count: 0,
    historical_window_months: 6,
    historical_projected_p25_amount: null,
    historical_projected_p50_amount: null,
    historical_projected_p75_amount: null,
    historical_eta_date: null,
    historical_unavailable_reason: 'insufficient_history',
  },
  categories: [],
  leaf_allocations: [],
  tags: [],
}

describe('buildExpenseKpiBlock', () => {
  it('uses the backend dynamic daily budget instead of static month pacing', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN, 'HKD')

    expect(block.expenseBudgetLine).toMatchObject({
      budget: 3000,
      spent: 100,
      dailyBudget: 322.22,
      currency: 'HKD',
      paceMarker: 0.1,
    })
  })

  it('uses Settings currency when a stale budget response disagrees', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN, 'USD')

    expect(block.currency).toBe('USD')
    expect(block.expenseBudgetLine?.currency).toBe('USD')
  })

  it('shows today spend against the backend daily budget in the toolbar', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN, 'HKD')

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

    expect(screen.getAllByText('/')).toHaveLength(2)
    expect(
      screen.getByRole('img', {
        name: /Daily budget pace 322\.22 HKD, spent 100\.00 HKD/,
      })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('img', {
        name: /About 3 percent; 1 filled segments, pace marker at 10 percent/,
      })
    ).toBeInTheDocument()
  })

  it('colors spending beyond the monthly pace marker red when the plan is in deficit', () => {
    const deficitPlan: BudgetPlanResponse = {
      ...BUDGET_PLAN,
      total_amount: 33_750,
      allocated_amount: 33_750,
      spent: 25_769.53,
      remaining: 7_980.47,
      utilization_pct: 76.35,
      pace: {
        ...BUDGET_PLAN.pace,
        status: 'deficit',
        expected_pct: 70.48,
        actual_pct: 76.35,
        delta_pct: 5.87,
        reserve_amount: 0,
        deficit_amount: 1_981.71,
        historical_risk_pct: 61.81,
        historical_risk_band: 'high',
      },
    }
    const block = buildExpenseKpiBlock(null, deficitPlan, 'HKD')

    const { container } = render(
      <ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />
    )

    expect(container.querySelectorAll('rect[fill="#dc2626"]')).toHaveLength(3)
  })
})

describe('OverviewKpiRow period contract', () => {
  it('uses canonical totals and does not manufacture a percentage across zero', () => {
    const baseComparison = {
      percentage_state: 'available',
      percentage_unavailable_reason: null,
    } as const
    const period = {
      start_date: '2026-01-30',
      end_date: '2026-07-30',
      previous_start_date: '2025-07-30',
      previous_end_date: '2026-01-29',
      reporting_currency: 'HKD',
      position_granularity: 'month',
      flow_granularity: 'month',
      positions: [
        { date: '2026-01-30', net_worth: 90_000, liquid_assets: 96_000 },
        { date: '2026-07-30', net_worth: 93_144.81, liquid_assets: 102_269.6 },
      ],
      flows: [
        {
          start_date: '2026-01-30',
          end_date: '2026-04-30',
          income: 100_000,
          expense: 95_000,
          is_partial: false,
        },
        {
          start_date: '2026-05-01',
          end_date: '2026-07-30',
          income: 120_330.34,
          expense: 107_863.14,
          is_partial: true,
        },
      ],
      net_worth: {
        current: 93_144.81,
        baseline: -5092.46,
        absolute_change: 98_237.27,
        percentage_change: null,
        percentage_state: 'unavailable',
        percentage_unavailable_reason: 'crosses_zero',
        basis: 'range_start',
      },
      liquid_assets: {
        current: 102_269.6,
        baseline: 1120,
        absolute_change: 101_149.6,
        percentage_change: 9029.43,
        basis: 'range_start',
        ...baseComparison,
      },
      income: {
        current: 220_330.34,
        baseline: 23_331.23,
        absolute_change: 196_999.11,
        percentage_change: 844.36,
        basis: 'prior_period',
        ...baseComparison,
      },
      expense: {
        current: 202_863.14,
        baseline: 18_432.51,
        absolute_change: 184_430.63,
        percentage_change: 1000.57,
        basis: 'prior_period',
        ...baseComparison,
      },
    } satisfies QuantOverviewPeriodResponse

    render(
      <MemoryRouter>
        <OverviewKpiRow
          period={period}
          isLoading={false}
          reportingCurrency="HKD"
          selectedPeriod="custom"
          startDate="2026-01-30"
          endDate="2026-07-30"
        />
      </MemoryRouter>
    )

    expect(screen.getByText('Crossed zero')).toBeInTheDocument()
    expect(screen.queryByText(/1,929/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('220,330.34 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('202,863.14 HKD')).toBeInTheDocument()
    expect(screen.queryByText('vs prior period')).not.toBeInTheDocument()
    expect(screen.queryByText('over selected period')).not.toBeInTheDocument()
    const netWorthTrend = screen.getByRole('img', {
      name: 'Net wealth trend for selected period',
    })
    expect(netWorthTrend).toBeInTheDocument()
    expect(netWorthTrend.querySelector('g[data-layer="above-area"]')).toBeInTheDocument()
    expect(netWorthTrend.querySelector('g[data-layer="below-area"]')).toBeInTheDocument()
    expect(netWorthTrend.querySelector('line[stroke-dasharray="3 3"]')).toBeInTheDocument()
    expect(
      netWorthTrend.querySelector('linearGradient[data-layer="above-fill"] stop[offset="0%"]')
    ).toHaveAttribute('stop-opacity', '0.025')
    expect(
      netWorthTrend.querySelector('linearGradient[data-layer="below-fill"] stop[offset="0%"]')
    ).toHaveAttribute('stop-opacity', '0.04')
    expect(
      netWorthTrend.querySelector('linearGradient[data-layer="below-fill"] stop[offset="100%"]')
    ).toHaveAttribute('stop-opacity', '0.14')
    const netWorthTrendPath = netWorthTrend.querySelector('g[data-layer="above-line"] path')
    expect(netWorthTrendPath).toHaveAttribute('d', expect.stringMatching(/^M 0\.00 .* 240\.00 /))
    expect(netWorthTrendPath).toHaveAttribute('d', expect.stringContaining('C'))
    expect(netWorthTrendPath).toHaveAttribute('stroke-opacity', '0.88')
    expect(netWorthTrendPath).toHaveAttribute('stroke', '#2F7D45')
    expect(netWorthTrend.querySelector('g[data-layer="below-line"] path')).toHaveAttribute(
      'stroke',
      '#B45A66'
    )
    expect(screen.getByRole('img', { name: 'Cash trend for selected period' })).toBeInTheDocument()
    expect(
      screen.getByRole('img', { name: 'Income trend for selected period' })
    ).toBeInTheDocument()
    const expensesTrend = screen.getByRole('img', {
      name: 'Expenses trend for selected period',
    })
    expect(expensesTrend.querySelector('g[data-layer="above-line"] path')).toHaveAttribute(
      'stroke',
      '#B45A66'
    )
    expect(expensesTrend.querySelector('g[data-layer="below-line"] path')).toHaveAttribute(
      'stroke',
      '#2F7D45'
    )
    expect(screen.getByRole('link', { name: 'Open Net wealth trend' })).toHaveAttribute(
      'href',
      '/quant/net-worth?period=custom&start=2026-01-30&end=2026-07-30'
    )
    expect(screen.getByRole('link', { name: 'Open Cash trend' })).toHaveAttribute(
      'href',
      '/quant/cash?period=custom&start=2026-01-30&end=2026-07-30'
    )
    expect(screen.getByRole('link', { name: 'Open Income trend' })).toHaveAttribute(
      'href',
      '/quant/income?period=custom&start=2026-01-30&end=2026-07-30'
    )
    expect(screen.getByRole('link', { name: 'Open Expenses trend' })).toHaveAttribute(
      'href',
      '/quant/expenses?period=custom&start=2026-01-30&end=2026-07-30'
    )
  })
})

describe('aggregateSavingsGoalKpi', () => {
  it('derives total savings from active and completed savings goals', () => {
    const goals = [
      {
        id: 'active-savings',
        kind: 'savings',
        title: 'Emergency fund',
        status: 'active',
        priority: 'critical',
        savings: {
          funding_mode: 'virtual',
          funding_account: {
            id: 'goal-account-1',
            name: 'Emergency fund account',
            currency_code: 'HKD',
            is_virtual: true,
            current_balance: 20_000,
          },
          target_amount: 60_000,
          current_amount: 20_000,
          percentage: 33.33,
          funded: false,
          source_breakdown: [],
        },
        created_at: '2026-07-16T00:00:00Z',
        updated_at: '2026-07-16T00:00:00Z',
      },
      {
        id: 'completed-savings',
        kind: 'savings',
        title: 'Laptop',
        status: 'completed',
        priority: 'standard',
        savings: {
          funding_mode: 'existing',
          funding_account: {
            id: 'account-2',
            name: 'Laptop account',
            currency_code: 'HKD',
            is_virtual: false,
            current_balance: 15_000,
          },
          target_amount: 15_000,
          current_amount: 15_000,
          percentage: 100,
          funded: true,
          source_breakdown: [],
        },
        created_at: '2026-07-16T00:00:00Z',
        updated_at: '2026-07-16T00:00:00Z',
      },
      {
        id: 'draft-savings',
        kind: 'savings',
        title: 'Later',
        status: 'draft',
        priority: 'standard',
        savings: {
          funding_mode: 'virtual',
          funding_account: {
            id: 'goal-account-3',
            name: 'Later account',
            currency_code: 'HKD',
            is_virtual: true,
            current_balance: 5_000,
          },
          target_amount: 10_000,
          current_amount: 5_000,
          percentage: 50,
          funded: false,
          source_breakdown: [],
        },
        created_at: '2026-07-16T00:00:00Z',
        updated_at: '2026-07-16T00:00:00Z',
      },
    ] as Goal[]

    expect(aggregateSavingsGoalKpi(goals, 'HKD')).toEqual({
      savingsTotal: 35_000,
      savingsTargetTotal: 75_000,
      unavailableReason: null,
    })
  })

  it('never labels a native mixed-currency sum as the reporting currency', () => {
    const hkdGoal = {
      id: 'hkd-savings',
      kind: 'savings',
      title: 'Emergency fund',
      status: 'active',
      priority: 'critical',
      savings: {
        funding_mode: 'virtual',
        funding_account: {
          id: 'goal-account-hkd',
          name: 'Emergency fund account',
          currency_code: 'HKD',
          is_virtual: true,
          current_balance: 20_000,
        },
        target_amount: 60_000,
        current_amount: 20_000,
        percentage: 33.33,
        funded: false,
        source_breakdown: [],
      },
      created_at: '2026-07-16T00:00:00Z',
      updated_at: '2026-07-16T00:00:00Z',
    } as Goal
    const usdGoal = {
      ...hkdGoal,
      id: 'usd-savings',
      savings: {
        ...hkdGoal.savings,
        funding_account: {
          ...hkdGoal.savings?.funding_account,
          id: 'goal-account-usd',
          currency_code: 'USD',
        },
        current_amount: 1_000,
        target_amount: 5_000,
      },
    } as Goal

    expect(aggregateSavingsGoalKpi([hkdGoal, usdGoal], 'HKD')).toEqual({
      savingsTotal: null,
      savingsTargetTotal: null,
      unavailableReason: 'mixed-currencies',
    })
  })

  it('does not relabel a single foreign-currency Goal without an FX reporting amount', () => {
    const usdGoal = {
      id: 'usd-savings',
      kind: 'savings',
      title: 'USD reserve',
      status: 'active',
      priority: 'standard',
      savings: {
        funding_mode: 'virtual',
        funding_account: {
          id: 'goal-account-usd',
          name: 'USD reserve account',
          currency_code: 'USD',
          is_virtual: true,
          current_balance: 1_000,
        },
        target_amount: 5_000,
        current_amount: 1_000,
        percentage: 20,
        funded: false,
        source_breakdown: [],
      },
      created_at: '2026-07-16T00:00:00Z',
      updated_at: '2026-07-16T00:00:00Z',
    } as Goal

    expect(aggregateSavingsGoalKpi([usdGoal], 'HKD')).toEqual({
      savingsTotal: null,
      savingsTargetTotal: null,
      unavailableReason: 'reporting-conversion-required',
    })
  })

  it('does not throw while the nullable reporting-currency setting is loading', () => {
    expect(aggregateSavingsGoalKpi([], null)).toEqual({
      savingsTotal: 0,
      savingsTargetTotal: 0,
      unavailableReason: null,
    })
  })
})
