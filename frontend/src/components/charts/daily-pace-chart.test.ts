import { describe, expect, it } from 'vitest'
import { getSpacedDateTicks } from './daily-pace-chart'

const monthsFrom = (start: number, count: number) => Array.from({ length: count }, (_, index) => ({
  date: new Date(Date.UTC(2026, start - 1 + index, 1)).toISOString().slice(0, 7),
}))

describe('spaced date ticks', () => {
  it('spaces every three months from the first month without appending the last month', () => {
    expect(getSpacedDateTicks(monthsFrom(5, 11))).toEqual([
      '2026-05', '2026-08', '2026-11', '2027-02',
    ])
  })
  it('moves with the window instead of anchoring to calendar quarters', () => {
    expect(getSpacedDateTicks(monthsFrom(6, 11))).toEqual([
      '2026-06', '2026-09', '2026-12', '2027-03',
    ])
    expect(getSpacedDateTicks(monthsFrom(4, 11))).toEqual([
      '2026-04', '2026-07', '2026-10', '2027-01',
    ])
  })
  it('does not add a non-interval endpoint to short windows', () => {
    expect(getSpacedDateTicks([])).toEqual([])
    expect(getSpacedDateTicks(monthsFrom(12, 1))).toEqual(['2026-12'])
    expect(getSpacedDateTicks(monthsFrom(10, 2))).toEqual(['2026-10'])
  })
})
