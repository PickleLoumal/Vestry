import { describe, expect, it } from 'vitest'

import {
  EDUCATION_CURRENT_EARMARKED,
  EDUCATION_DCF_COMPONENTS,
  EDUCATION_MODEL_ASSUMPTIONS,
  EDUCATION_MONTE_CARLO_POINTS,
  EDUCATION_PRESENT_VALUE_GAP,
  EDUCATION_PRESENT_VALUE_TARGET,
  EDUCATION_REQUIRED_ANNUAL_CONTRIBUTION,
  EDUCATION_TARGET_2038,
  buildEducationCashflowSchedule,
  buildEducationDcfComponents,
  buildEducationMonteCarloPoints,
  presentValue,
  requiredAnnualContribution,
} from './educationCapitalModel'

describe('educationCapitalModel', () => {
  it('treats HK$17.4M as the 2038 future target, not the 2026 starting value', () => {
    const firstPoint = EDUCATION_MONTE_CARLO_POINTS[0]
    const targetPoint = EDUCATION_MONTE_CARLO_POINTS.at(-1)

    expect(firstPoint.year).toBe(2026)
    expect(firstPoint.p50).toBe(EDUCATION_CURRENT_EARMARKED)
    expect(firstPoint.p50).not.toBe(EDUCATION_TARGET_2038)
    expect(targetPoint?.year).toBe(2038)
    expect(targetPoint?.p50).toBe(EDUCATION_TARGET_2038)
  })

  it('discounts the 2038 target back to a 2026 present value', () => {
    const expectedPresentValue = Math.round(
      presentValue(
        EDUCATION_TARGET_2038,
        EDUCATION_MODEL_ASSUMPTIONS.targetYear,
        EDUCATION_MODEL_ASSUMPTIONS.discountRate,
        EDUCATION_MODEL_ASSUMPTIONS.startYear
      )
    )

    expect(EDUCATION_PRESENT_VALUE_TARGET).toBe(expectedPresentValue)
    expect(EDUCATION_PRESENT_VALUE_TARGET).toBeLessThan(EDUCATION_TARGET_2038)
  })

  it('calculates the annual top-up needed for the base P50 path', () => {
    const annualContribution = Math.round(requiredAnnualContribution())

    expect(EDUCATION_REQUIRED_ANNUAL_CONTRIBUTION).toBe(annualContribution)
    expect(EDUCATION_REQUIRED_ANNUAL_CONTRIBUTION).toBeGreaterThan(0)
    expect(EDUCATION_PRESENT_VALUE_GAP).toBe(
      EDUCATION_PRESENT_VALUE_TARGET - EDUCATION_CURRENT_EARMARKED
    )
  })

  it('keeps percentile paths ordered for every year', () => {
    for (const point of EDUCATION_MONTE_CARLO_POINTS) {
      expect(point.p0).toBeLessThanOrEqual(point.p10)
      expect(point.p10).toBeLessThanOrEqual(point.p50)
      expect(point.p50).toBeLessThanOrEqual(point.p90)
    }
  })

  it('keeps the 2038 target schedule tied to DCF components', () => {
    const schedule = buildEducationCashflowSchedule()
    const targetRow = schedule.find((row) => row.year === EDUCATION_MODEL_ASSUMPTIONS.targetYear)

    expect(targetRow?.totalOutflow).toBe(EDUCATION_TARGET_2038)
    expect(targetRow?.k12Outflow).toBe(EDUCATION_MODEL_ASSUMPTIONS.futureTargetComponents.k12)
    expect(targetRow?.universityOutflow).toBe(
      EDUCATION_MODEL_ASSUMPTIONS.futureTargetComponents.university
    )
  })

  it('rebuilds stable model outputs from exported assumptions', () => {
    expect(buildEducationDcfComponents()).toEqual(EDUCATION_DCF_COMPONENTS)
    expect(buildEducationMonteCarloPoints()).toEqual(EDUCATION_MONTE_CARLO_POINTS)
  })
})
