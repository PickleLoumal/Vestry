import type { Goal } from '@/components/goals/api'
import { aggregateGoalFundingKpi } from '@/components/goals/fundingTotals'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { QuantReport } from '@/shared/api/generated/model'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { ExpenseKpiToolbarPanel, OverviewKpiRow, buildExpenseKpiBlock } from './OverviewKpiRow'

const BUDGET_PLAN: BudgetPlanResponse = {
  availability: 'available',
  unavailable_reason: null,
  issues: [],
  query_scope: {
    ledger_id: 'ledger-test',
    entity_scope: 'ledger:ledger-test',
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
    const monthlyStrips = screen.getAllByRole('img', {
      name: /About 3 percent; .*pace marker at 10 percent, projected marker at 17 percent/,
    })
    expect(monthlyStrips).toHaveLength(1)
    expect(monthlyStrips[0]?.querySelectorAll('rect')).toHaveLength(40)
    expect(monthlyStrips[0]?.querySelector('svg')).toHaveAttribute('width', '158')
    const utilizationRing = screen.getByRole('img', { name: 'Budget used 3.3 percent' })
    expect(utilizationRing).toHaveAttribute('width', '24')
    expect(utilizationRing).toHaveAttribute('height', '24')
    expect(utilizationRing.querySelectorAll('line')).toHaveLength(16)
    expect(utilizationRing.nextElementSibling).toHaveTextContent('3.3%')
    expect(screen.getByRole('button', { name: 'Show monthly pace details' })).toHaveClass(
      'electron-no-drag'
    )
  })

  it('renders KWD KPI amounts with three minor-unit digits', () => {
    const kwdPlan = {
      ...BUDGET_PLAN,
      currency: 'KWD',
      daily_budget_amount: 322.222,
    }
    const block = buildExpenseKpiBlock(null, kwdPlan, 'KWD')

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100.111} todayCurrency="KWD" />)

    expect(
      screen.getByRole('img', {
        name: /Daily budget pace 322\.222 KWD, spent 100\.111 KWD/,
      })
    ).toBeInTheDocument()
  })

  it('shows budget utilization beside the current month savings rate in the hover card', () => {
    const report = {
      metrics: {
        expense_mtd_month: {
          current_mtd_expense: 2_400,
          prior_mtd_expense: 2_100,
        },
        income_mtd_month: {
          current_mtd_income: 8_000,
          prior_mtd_income: 7_500,
        },
      },
    } as QuantReport
    const block = buildExpenseKpiBlock(report, BUDGET_PLAN, 'HKD')

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

    expect(screen.queryByText('Budget used')).not.toBeInTheDocument()
    expect(screen.queryByText('Savings rate')).not.toBeInTheDocument()
    expect(screen.getByText('Reserved')).toBeInTheDocument()
    expect(screen.getByText('6.7%').parentElement).toHaveClass('text-emerald-ink')
    const hoverCard = screen.getByText('Monthly budget').parentElement
    expect(hoverCard).toHaveClass(
      '[--vestry-type-money-size:20px]',
      '[--vestry-type-money-line-height:24px]',
      '[--vestry-type-money-weight:400]',
      'pointer-events-auto'
    )
    expect(hoverCard).not.toHaveClass('before:-top-3', 'before:h-3')
    expect(hoverCard?.querySelectorAll('.border-t')).toHaveLength(0)
    expect(screen.getByText('Actual')).toBeInTheDocument()
    expect(screen.getByText('Expected')).toBeInTheDocument()
    expect(screen.getByText('Projected')).toBeInTheDocument()
    expect(screen.getByText('Daily budget')).toBeInTheDocument()
    expect(screen.queryByText('Budget position')).not.toBeInTheDocument()
    expect(screen.queryByText(/under pace/)).not.toBeInTheDocument()
    expect(screen.queryByText(/saved this month/)).not.toBeInTheDocument()
  })

  it('keeps monthly details open while the pointer crosses from trigger to card', () => {
    vi.useFakeTimers()
    try {
      const block = buildExpenseKpiBlock(null, BUDGET_PLAN, 'HKD')
      render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

      const trigger = screen.getByRole('button', { name: 'Show monthly pace details' })
      const disclosure = trigger.parentElement
      const hoverCard = screen.getByText('Monthly budget').parentElement
      expect(disclosure).not.toBeNull()
      expect(hoverCard).toHaveClass('hidden')

      fireEvent.pointerEnter(disclosure as HTMLElement)
      expect(trigger).toHaveAttribute('aria-expanded', 'true')
      expect(hoverCard).not.toHaveClass('hidden')

      fireEvent.pointerLeave(disclosure as HTMLElement)
      fireEvent.pointerEnter(hoverCard as HTMLElement)
      act(() => vi.advanceTimersByTime(200))
      expect(hoverCard).not.toHaveClass('hidden')

      fireEvent.pointerLeave(hoverCard as HTMLElement)
      act(() => vi.advanceTimersByTime(200))
      expect(trigger).toHaveAttribute('aria-expanded', 'false')
      expect(hoverCard).toHaveClass('hidden')
    } finally {
      vi.useRealTimers()
    }
  })

  it('renders the Budget scale projected position in purple', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN, 'HKD')

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

    const monthlyStrips = screen.getAllByRole('img', { name: /About 3 percent/ })
    expect(monthlyStrips).toHaveLength(1)
    for (const strip of monthlyStrips) {
      expect(strip.querySelectorAll('rect[fill="#8b7cf0"]')).toHaveLength(1)
    }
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

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

    const monthlyStrips = screen.getAllByRole('img', { name: /About 76 percent/ })
    expect(screen.getByText('Deficit')).toBeInTheDocument()
    expect(screen.getByText('5.9%').parentElement).toHaveClass('text-rose-ink')
    expect(monthlyStrips).toHaveLength(1)
    for (const strip of monthlyStrips) {
      expect(strip.querySelectorAll('rect[fill="#dc2626"]').length).toBeGreaterThan(0)
    }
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

describe('aggregateGoalFundingKpi', () => {
  const fundedGoal = (
    id: string,
    currency: string,
    currentAmount: string,
    targetAmount: string,
    lifecycleState: Goal['lifecycle_state'] = 'active'
  ): Goal => ({
    id,
    lifecycle_state: lifecycleState,
    definition: {
      id: `${id}-definition`,
      revision_number: 1,
      title: id,
      purpose: null,
      priority: 'medium',
      effective_from: '2026-07-16',
      factors: [],
      funding_plan: { currency, target_amount: targetAmount },
      metadata: {},
      recorded_at: '2026-07-16T00:00:00Z',
    },
    assessment: null,
    funding: {
      binding_revision: 1,
      funding_mode: 'virtual',
      funding_account: {
        id: `${id}-account`,
        name: `${id} account`,
        currency_code: currency,
        is_virtual: true,
        current_balance: currentAmount,
      },
      current_amount: currentAmount,
      status: 'below_target',
      source_breakdown: [],
      availability: 'available',
      as_of: '2026-08-07',
      captured_at: '2026-08-07T23:59:59Z',
      source_record_key: `${id}:funding:1`,
      source_revision: 'ledger@1',
      scope_payload: {
        scope_kind: 'goal_funding_progress',
        ledger_id: 'ledger-1',
        goal_id: id,
        definition_revision_id: `${id}-definition`,
        binding_revision: 1,
        funding_account_id: `${id}-account`,
        currency,
        as_of: '2026-08-07',
        evaluator_version: 'goal-funding-v1',
      },
      scope_fingerprint: 'a'.repeat(64),
      evaluator_version: 'goal-funding-v1',
    },
    created_at: '2026-07-16T00:00:00Z',
    updated_at: '2026-07-16T00:00:00Z',
  })

  it('derives totals only from active funded Goals', () => {
    const goals = [
      fundedGoal('active-funding', 'HKD', '20000', '60000'),
      fundedGoal('archived-funding', 'HKD', '15000', '15000', 'archived'),
      fundedGoal('draft-funding', 'HKD', '5000', '10000', 'draft'),
    ]

    expect(aggregateGoalFundingKpi(goals, 'HKD')).toEqual({
      fundingTotal: '20000',
      fundingTargetTotal: '60000',
      unavailableReason: null,
    })
  })

  it('never labels a native mixed-currency sum as the reporting currency', () => {
    const hkdGoal = fundedGoal('hkd-funding', 'HKD', '20000', '60000')
    const usdGoal = fundedGoal('usd-funding', 'USD', '1000', '5000')

    expect(aggregateGoalFundingKpi([hkdGoal, usdGoal], 'HKD')).toEqual({
      fundingTotal: null,
      fundingTargetTotal: null,
      unavailableReason: 'mixed-currencies',
    })
  })

  it('does not relabel a single foreign-currency Goal without an FX reporting amount', () => {
    const usdGoal = fundedGoal('usd-funding', 'USD', '1000', '5000')

    expect(aggregateGoalFundingKpi([usdGoal], 'HKD')).toEqual({
      fundingTotal: null,
      fundingTargetTotal: null,
      unavailableReason: 'reporting-conversion-required',
    })
  })

  it('does not throw while the nullable reporting-currency setting is loading', () => {
    expect(aggregateGoalFundingKpi([], null)).toEqual({
      fundingTotal: '0',
      fundingTargetTotal: '0',
      unavailableReason: null,
    })
  })

  it('sums multiple high-precision values above the JS safe integer boundary exactly', () => {
    const first = fundedGoal(
      'large-funding-1',
      'HKD',
      '9007199254740993.123456',
      '9007199254740999.999999'
    )
    const second = fundedGoal('large-funding-2', 'HKD', '2.000001', '0.000001')

    expect(aggregateGoalFundingKpi([first, second], 'HKD')).toEqual({
      fundingTotal: '9007199254740995.123457',
      fundingTargetTotal: '9007199254741000',
      unavailableReason: null,
    })
  })
})
