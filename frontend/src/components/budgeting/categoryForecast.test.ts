import type { BudgetPlanCategoryItem, BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { BudgetCategoryForecast } from '@/shared/api/generated/model/budgetCategoryForecast'
import { describe, expect, it } from 'vitest'
import { categoryForecast } from './categoryForecast'

const plan = {
  month: '2026-10',
  period_start: '2026-10-01',
  period_end: '2026-10-31',
  as_of_date: '2026-10-10',
  period_day_count: 31,
  currency: 'HKD',
} as BudgetPlanResponse
const category = {
  category_id: 'food',
  allocated_amount: 310,
  spent: 100,
} as BudgetPlanCategoryItem

describe('server category forecast adapter', () => {
  it('uses server projections and dates without independently estimating them', () => {
    const forecast = {
      period_state: 'current',
      observed_day_count: 10,
      status: 'runs_out',
      daily_spend: [10, 20],
      cumulative_spend: [10, 30],
      projected_cumulative_spend: [105, 110],
      daily_rate: 5,
      projected_month_end_amount: 205,
      exhaustion_day: 16.5,
      exhaustion_date: '2026-10-17',
      projected_utilization_pct: 66.129,
      pace_ratio: 0.5,
      remaining_daily_amount: 9.25,
    } as BudgetCategoryForecast
    expect(categoryForecast(plan, { ...category, forecast })).toMatchObject({
      projected: 205,
      projectedSeries: [105, 110],
      rate: 5,
      exhaustionDay: 16.5,
      exhaustionDate: '2026-10-17',
      projectedPct: 66.129,
      paceRatio: 0.5,
      remainingDaily: 9.25,
      actual: [
        { day: 1, amount: 10, cumulative: 10 },
        { day: 2, amount: 20, cumulative: 30 },
      ],
    })
  })
  it('keeps absent forecasts unavailable even when an aggregate total exists', () => {
    expect(categoryForecast(plan, category)).toMatchObject({
      projected: null,
      rate: null,
      exhaustionDay: null,
      actual: [],
      daily: null,
    })
  })
  it('does not invent cumulative history from malformed series', () => {
    expect(
      categoryForecast(plan, {
        ...category,
        forecast: { daily_spend: [10], cumulative_spend: [] } as unknown as BudgetCategoryForecast,
      }).actual
    ).toEqual([])
  })
})
