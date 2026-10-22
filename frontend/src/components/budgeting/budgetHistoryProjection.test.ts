import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { describe, expect, it } from 'vitest'
import { buildBudgetSpendingProjection, shiftBudgetMonth } from './budgetHistoryProjection'
import type { BudgetUtilizationMonthPoint } from './useBudgetUtilizationHistory'

const point = (month: string, spent: number): BudgetUtilizationMonthPoint => ({
  month,
  spent,
  availability: 'available',
  currency: 'HKD',
  budgetAssumed: false,
  shortLabel: month,
  longLabel: month,
  utilizationPct: 50,
  totalAmount: 20_000,
  isCurrentMonth: month === '2026-10',
  isComplete: month !== '2026-10',
})
const plan = (estimate: number | null) =>
  ({
    month: '2026-10',
    currency: 'HKD',
    pace: { projected_month_end_amount: estimate },
  }) as BudgetPlanResponse

describe('budget spending projection', () => {
  it('keeps six past months, current month and five future months across year boundaries', () => {
    const rows = buildBudgetSpendingProjection(
      '2026-10',
      [point('2026-09', 200), point('2026-10', 120)],
      plan(300),
      200
    )
    expect(rows.map((row) => row.date)).toEqual([
      '2026-04',
      '2026-05',
      '2026-06',
      '2026-07',
      '2026-08',
      '2026-09',
      '2026-10',
      '2026-11',
      '2026-12',
      '2027-01',
      '2027-02',
      '2027-03',
    ])
    expect(rows[5]).toMatchObject({ actual: 200, projected: null })
    expect(rows[5].comparable).toBeNull()
    expect(rows[6]).toMatchObject({ actual: 120, projected: 180 })
    expect(rows.slice(7).every((row) => row.actual === null && row.projected === 200)).toBe(true)
    expect(shiftBudgetMonth('2026-01', -6)).toBe('2025-07')
  })

  it('uses category canonical month-end estimates and preserves measured comparable spending', () => {
    const categoryPlan = {
      ...plan(9_999),
      categories: [{ category_id: 'food', forecast: { projected_month_end_amount: 80 } }],
    } as BudgetPlanResponse
    const rows = buildBudgetSpendingProjection(
      '2026-10',
      [{ ...point('2026-09', 100), comparableSpent: 37 }, point('2026-10', 60)],
      categoryPlan,
      75,
      'food'
    )
    expect(rows[5]).toMatchObject({ actual: 100, comparable: 37 })
    expect(rows[6]).toMatchObject({ actual: 60, projected: 20 })
    expect(rows.slice(7).every((row) => row.projected === 75)).toBe(true)
  })

  it('keeps unavailable spending and forecasts distinct from zero', () => {
    const rows = buildBudgetSpendingProjection('2026-10', [], null, null)
    expect(rows.every((row) => row.actual === null && row.projected === null)).toBe(true)
    const zero = buildBudgetSpendingProjection('2026-10', [point('2026-10', 0)], plan(0), 0)
    expect(zero[6]).toMatchObject({ actual: 0, projected: 0 })
    expect(zero[7]).toMatchObject({ actual: null, projected: 0 })
  })

  it('never adds the full month-end estimate on top of actuals or projects negative remaining spend', () => {
    const rows = buildBudgetSpendingProjection('2026-10', [point('2026-10', 400)], plan(300), 200)
    expect(rows[6]).toMatchObject({ actual: 400, projected: 0 })
  })

  it('rejects a different month or currency and does not invent a current-month forecast', () => {
    const points = [point('2026-10', 120)]
    for (const currentPlan of [
      null,
      plan(null),
      { ...plan(300), month: '2026-09' },
      { ...plan(300), currency: 'USD' },
    ]) {
      expect(
        buildBudgetSpendingProjection('2026-10', points, currentPlan, 200)[6].projected
      ).toBeNull()
    }
  })
})
