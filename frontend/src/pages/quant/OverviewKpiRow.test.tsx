import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ExpenseKpiToolbarPanel, buildExpenseKpiBlock } from './OverviewKpiRow'

const BUDGET_PLAN: BudgetPlanResponse = {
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
  tags: [],
}

describe('buildExpenseKpiBlock', () => {
  it('uses the backend dynamic daily budget instead of static month pacing', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN)

    expect(block.expenseBudgetLine).toMatchObject({
      budget: 3000,
      spent: 100,
      dailyBudget: 322.22,
      currency: 'HKD',
      paceMarker: 0.1,
    })
  })

  it('shows today spend against the backend daily budget in the toolbar', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN)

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
    const block = buildExpenseKpiBlock(null, deficitPlan)

    const { container } = render(
      <ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />
    )

    expect(container.querySelectorAll('rect[fill="#dc2626"]')).toHaveLength(3)
  })
})
