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
    })
  })

  it('shows today spend against the backend daily budget in the toolbar', () => {
    const block = buildExpenseKpiBlock(null, BUDGET_PLAN)

    render(<ExpenseKpiToolbarPanel block={block} todaySpent={100} todayCurrency="HKD" />)

    expect(screen.getAllByText('/')).toHaveLength(2)
    expect(
      screen.getByRole('img', {
        name: /Daily budget pace HK\$322\.22, spent HK\$100\.00/,
      })
    ).toBeInTheDocument()
  })
})
