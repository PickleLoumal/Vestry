import { describe, expect, it } from 'vitest'
import { budgetAllocationStatsGroups } from './budgetAllocationStats'

describe('budget allocation statistics', () => {
  it('preserves measured zeros without inventing a coefficient of variation', () => {
    const groups = budgetAllocationStatsGroups(
      {
        amount: 500,
        threeMonthAverage: 0,
        allocationStats: {
          meanAmount: 0,
          standardDeviationAmount: 0,
          coefficientOfVariation: null,
          p75Amount: 0,
          p90Amount: 0,
          p95Amount: 0,
          activeMonths: 0,
          zeroMonths: 6,
        },
      },
      (amount) => amount
    )
    const rows = new Map(groups.flatMap((group) => group.rows.map((row) => [row.label, row.value])))
    expect(rows.get('Mean')).toBe(0)
    expect(rows.get('3 mo avg')).toBe(0)
    expect(rows.get('P95 tail')).toBe(0)
    expect(rows.get('Reserve hint')).toBe(0)
    expect(rows.get('Buffer need')).toBe(0)
    expect(rows.get('Active')).toBe('0 mo')
    expect(rows.get('Zero')).toBe('6 mo')
    expect(rows.has('CV')).toBe(false)
  })
})
