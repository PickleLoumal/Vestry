import { describe, expect, it } from 'vitest'
import { budgetPaceRulerGeometry } from './budgetPaceRulerGeometry'

describe('budget pace ruler scale', () => {
  it.each([0, 0.7, 1])('keeps the budget at the end for utilization %s', (actual) => {
    const geometry = budgetPaceRulerGeometry(500, 2, 0, actual, 0.9)
    expect(geometry.position(1)).toBe(geometry.endX + geometry.tickWidth / 2)
    expect(geometry.position(actual)).toBeLessThanOrEqual(geometry.position(1))
  })

  it.each([1, 1.5, 2])('uses one proportional scale for all amounts at DPR %s', (dpr) => {
    const spent = 16517.09 / 15000
    const expected = 13452.04 / 15000
    const projected = 19015.97 / 15000
    const geometry = budgetPaceRulerGeometry(468, dpr, 10.25, spent, projected)
    const start = geometry.position(0)
    const span = geometry.position(projected) - start
    for (const ratio of [expected, 1, spent, projected]) {
      expect(
        Math.abs(geometry.position(ratio) - start - (span * ratio) / projected)
      ).toBeLessThanOrEqual(1 / dpr)
    }
    expect(geometry.position(expected)).toBeLessThan(geometry.position(1))
    expect(geometry.position(1)).toBeLessThan(geometry.position(spent))
    expect(geometry.position(spent)).toBeLessThan(geometry.position(projected))
    expect(geometry.markerCenter(projected)).toBe(geometry.endX + geometry.tickWidth / 2)
  })

  it.each([null, 0.8, 1.5])(
    'fits actual overspend even with a smaller projection %s',
    (projected) => {
      const geometry = budgetPaceRulerGeometry(320, 2, 0, 2, projected)
      expect(geometry.position(1) - geometry.position(0)).toBe(
        (geometry.position(2) - geometry.position(0)) / 2
      )
      expect(geometry.remainingTicks).toEqual([])
    }
  )

  it('ignores unavailable values without generating invalid coordinates', () => {
    const geometry = budgetPaceRulerGeometry(320, 2, 0, Number.NaN, Number.POSITIVE_INFINITY)
    expect(geometry.maxRatio).toBe(1)
    expect(Number.isFinite(geometry.position(Number.NaN))).toBe(true)
    expect(geometry.markerCenter(Number.NaN)).toBeUndefined()
  })
})
