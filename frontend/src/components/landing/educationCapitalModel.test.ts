import { describe, expect, it } from 'vitest'

import {
  EDUCATION_90_CONFIDENCE_ROLLFORWARD,
  EDUCATION_BASE_LIABILITY,
  EDUCATION_CURRENT_EARMARKED,
  EDUCATION_DCF_COMPONENTS,
  EDUCATION_GLIDE_PATH,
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
  splitEducationLiabilityByCurrency,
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

  it('keeps landing liability table anchors aligned with the ladder chart trend', () => {
    const anchorYears = [2026, 2029, 2038, 2042, 2045]
    const anchorOutflows = anchorYears.map((year) => EDUCATION_BASE_LIABILITY[year])

    expect(anchorOutflows).toEqual([271_100, 591_155, 951_333, 2_337_859, 1_353_182])
    expect(anchorOutflows[0]).toBeLessThan(anchorOutflows[1])
    expect(anchorOutflows[1]).toBeLessThan(anchorOutflows[2])
    expect(anchorOutflows[2]).toBeLessThan(anchorOutflows[3])
    expect(anchorOutflows[3]).toBeGreaterThan(anchorOutflows[4])

    for (const year of anchorYears) {
      const split = splitEducationLiabilityByCurrency(year, EDUCATION_BASE_LIABILITY[year])
      expect(split.hkdVal + split.usdVal).toBe(EDUCATION_BASE_LIABILITY[year])
    }
  })

  it('keeps glide-path display ranges tied to Monte Carlo engine point assumptions', () => {
    expect(
      EDUCATION_GLIDE_PATH.map(({ yearsToGoal, equity, bond, cash, engineMu, engineSigma }) => ({
        yearsToGoal,
        equity,
        bond,
        cash,
        engineMu,
        engineSigma,
      }))
    ).toEqual([
      { yearsToGoal: '13+', equity: 85, bond: 12, cash: 3, engineMu: 0.06, engineSigma: 0.125 },
      {
        yearsToGoal: '9–12',
        equity: 70,
        bond: 25,
        cash: 5,
        engineMu: 0.055,
        engineSigma: 0.105,
      },
      {
        yearsToGoal: '6–8',
        equity: 55,
        bond: 38,
        cash: 7,
        engineMu: 0.0525,
        engineSigma: 0.0825,
      },
      {
        yearsToGoal: '3–5',
        equity: 35,
        bond: 45,
        cash: 20,
        engineMu: 0.044,
        engineSigma: 0.055,
      },
      {
        yearsToGoal: '1–2',
        equity: 18,
        bond: 42,
        cash: 40,
        engineMu: 0.04,
        engineSigma: 0.04,
      },
      {
        yearsToGoal: '0 / paying',
        equity: 10,
        bond: 30,
        cash: 60,
        engineMu: 0.036,
        engineSigma: 0.03,
      },
    ])
  })

  it('rebuilds the landing funding table from the 90% confidence contribution path', () => {
    const anchorYears = [2026, 2029, 2038, 2042, 2045]
    const anchorRows = anchorYears.map((year) => {
      const row = EDUCATION_90_CONFIDENCE_ROLLFORWARD.find((candidate) => candidate.year === year)
      expect(row).toBeDefined()
      return {
        year,
        opening: Math.round(row?.opening ?? 0),
        tuition: Math.round(row?.tuition ?? 0),
        contribution: Math.round(row?.contribution ?? 0),
        growth: Math.round(row?.growth ?? 0),
        closing: Math.round(row?.closing ?? 0),
      }
    })

    expect(anchorRows).toEqual([
      {
        year: 2026,
        opening: 9_600_000,
        tuition: 271_100,
        contribution: 571_378,
        growth: 594_017,
        closing: 10_494_295,
      },
      {
        year: 2029,
        opening: 12_446_169,
        tuition: 591_155,
        contribution: 571_378,
        growth: 745_583,
        closing: 13_171_975,
      },
      {
        year: 2038,
        opening: 18_410_045,
        tuition: 951_333,
        contribution: 571_378,
        growth: 793_324,
        closing: 18_823_414,
      },
      {
        year: 2042,
        opening: 16_138_908,
        tuition: 2_337_859,
        contribution: 0,
        growth: 496_838,
        closing: 14_297_887,
      },
      {
        year: 2045,
        opening: 12_693_387,
        tuition: 1_353_182,
        contribution: 0,
        growth: 408_247,
        closing: 11_748_452,
      },
    ])
  })

  it('rebuilds stable model outputs from exported assumptions', () => {
    expect(buildEducationDcfComponents()).toEqual(EDUCATION_DCF_COMPONENTS)
    expect(buildEducationMonteCarloPoints()).toEqual(EDUCATION_MONTE_CARLO_POINTS)
  })
})
