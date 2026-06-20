export type EducationCashflowScheduleRow = {
  year: number
  k12Outflow: number
  universityOutflow: number
  debentureOutflow: number
  totalOutflow: number
}

export type EducationMonteCarloPoint = {
  date: Date
  year: number
  p0: number
  p10: number
  p50: number
  p90: number
  annualContribution: number
  targetAmount: number
}

type EducationFundingAssumptions = {
  startYear: number
  targetYear: number
  futureEducationTarget: number
  currentEarmarkedCapital: number
  discountRate: number
  expectedReturn: number
  returnVolatility: number
  seed: number
  simulations: number
  futureTargetComponents: {
    debenture: number
    k12: number
    university: number
    contingency: number
  }
}

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max)

const roundCurrency = (value: number) => Math.round(value)

const compound = (rate: number, periods: number) => (1 + rate) ** periods

export const EDUCATION_MODEL_ASSUMPTIONS: EducationFundingAssumptions = {
  startYear: 2026,
  targetYear: 2038,
  futureEducationTarget: 17_400_000,
  currentEarmarkedCapital: 9_600_000,
  discountRate: 0.045,
  expectedReturn: 0.045,
  returnVolatility: 0.055,
  seed: 20_260_638,
  simulations: 2_000,
  futureTargetComponents: {
    debenture: 3_000_000,
    k12: 6_800_000,
    university: 6_100_000,
    contingency: 1_500_000,
  },
}

export function presentValue(
  amount: number,
  year: number,
  rate = EDUCATION_MODEL_ASSUMPTIONS.discountRate,
  startYear = EDUCATION_MODEL_ASSUMPTIONS.startYear
) {
  return amount / compound(rate, year - startYear)
}

export function requiredAnnualContribution(options = EDUCATION_MODEL_ASSUMPTIONS) {
  const years = options.targetYear - options.startYear
  const futureValueOfCurrent =
    options.currentEarmarkedCapital * compound(options.expectedReturn, years)
  const annuityFactor =
    options.expectedReturn === 0
      ? years
      : (compound(options.expectedReturn, years) - 1) / options.expectedReturn

  return Math.max(0, (options.futureEducationTarget - futureValueOfCurrent) / annuityFactor)
}

export function buildEducationCashflowSchedule(
  assumptions = EDUCATION_MODEL_ASSUMPTIONS
): EducationCashflowScheduleRow[] {
  const rows: EducationCashflowScheduleRow[] = []
  const target = assumptions.futureTargetComponents

  for (let year = assumptions.startYear; year <= assumptions.targetYear; year += 1) {
    const isTargetYear = year === assumptions.targetYear
    const k12Outflow = isTargetYear ? target.k12 : 0
    const universityOutflow = isTargetYear ? target.university : 0
    const debentureOutflow = isTargetYear ? target.debenture : 0
    const contingencyOutflow = isTargetYear ? target.contingency : 0

    rows.push({
      year,
      k12Outflow,
      universityOutflow,
      debentureOutflow,
      totalOutflow: k12Outflow + universityOutflow + debentureOutflow + contingencyOutflow,
    })
  }

  return rows
}

export function buildEducationDcfComponents(assumptions = EDUCATION_MODEL_ASSUMPTIONS) {
  const years = assumptions.targetYear - assumptions.startYear
  const presentValueTarget = roundCurrency(
    assumptions.futureEducationTarget / compound(assumptions.discountRate, years)
  )
  const annualContribution = roundCurrency(requiredAnnualContribution(assumptions))
  const futureValueOfCurrent = roundCurrency(
    assumptions.currentEarmarkedCapital * compound(assumptions.expectedReturn, years)
  )
  const futureFundingGap = Math.max(0, assumptions.futureEducationTarget - futureValueOfCurrent)
  const presentValueGap = Math.max(0, presentValueTarget - assumptions.currentEarmarkedCapital)

  return {
    targetYear: assumptions.targetYear,
    futureTarget: assumptions.futureEducationTarget,
    presentValueTarget,
    currentEarmarked: assumptions.currentEarmarkedCapital,
    presentValueGap: roundCurrency(presentValueGap),
    futureFundingGap: roundCurrency(futureFundingGap),
    requiredAnnualContribution: annualContribution,
    conservativeAnnualGrowth: assumptions.expectedReturn,
    futureTargetComponents: assumptions.futureTargetComponents,
  }
}

export type EducationDcfForecastRow = {
  year: number
  opening: number
  contribution: number
  growth: number
  closing: number
  discountFactor: number
  presentValue: number
}

/**
 * Year-by-year DCF roll-forward of the earmarked education capital: opening
 * balance compounds at the expected return, the required top-up is added, and
 * the closing balance is discounted back to today. Mirrors a corporate DCF
 * forecast (base year → projection periods → terminal), but every number is
 * derived from the funding assumptions — no fabricated line items.
 */
export function buildEducationDcfForecast(
  assumptions = EDUCATION_MODEL_ASSUMPTIONS
): EducationDcfForecastRow[] {
  const contribution = requiredAnnualContribution(assumptions)
  const rows: EducationDcfForecastRow[] = []
  let balance = assumptions.currentEarmarkedCapital

  for (let year = assumptions.startYear; year <= assumptions.targetYear; year += 1) {
    const isBase = year === assumptions.startYear
    const opening = balance
    const growth = isBase ? 0 : opening * assumptions.expectedReturn
    const periodContribution = isBase ? 0 : contribution
    const closing = isBase ? opening : opening + growth + periodContribution
    balance = closing

    const periods = year - assumptions.startYear
    const discountFactor = 1 / compound(assumptions.discountRate, periods)

    rows.push({
      year,
      opening: roundCurrency(opening),
      contribution: roundCurrency(periodContribution),
      growth: roundCurrency(growth),
      closing: roundCurrency(closing),
      discountFactor,
      presentValue: roundCurrency(closing * discountFactor),
    })
  }

  return rows
}

function createSeededRandom(seed: number) {
  let value = seed >>> 0
  return () => {
    value += 0x6d2b79f5
    let t = value
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4_294_967_296
  }
}

function normalRandom(rng: () => number) {
  const u1 = Math.max(rng(), Number.EPSILON)
  const u2 = Math.max(rng(), Number.EPSILON)
  return Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2)
}

function percentile(sortedValues: number[], pct: number) {
  if (sortedValues.length === 0) return 0
  const index = (pct / 100) * (sortedValues.length - 1)
  const lower = Math.floor(index)
  const upper = Math.ceil(index)
  if (lower === upper) return sortedValues[lower]
  const weight = index - lower
  return sortedValues[lower] * (1 - weight) + sortedValues[upper] * weight
}

function buildDeterministicPath(rate: number, annualContribution: number) {
  const points = new Map<number, number>()
  let balance = EDUCATION_MODEL_ASSUMPTIONS.currentEarmarkedCapital

  for (
    let year = EDUCATION_MODEL_ASSUMPTIONS.startYear;
    year <= EDUCATION_MODEL_ASSUMPTIONS.targetYear;
    year += 1
  ) {
    if (year === EDUCATION_MODEL_ASSUMPTIONS.startYear) {
      points.set(year, balance)
      continue
    }
    balance = balance * (1 + rate) + annualContribution
    points.set(year, balance)
  }

  return points
}

export function buildEducationMonteCarloPoints(
  assumptions = EDUCATION_MODEL_ASSUMPTIONS
): EducationMonteCarloPoint[] {
  const annualContribution = requiredAnnualContribution(assumptions)
  const snapshots = new Map<number, number[]>()
  const rng = createSeededRandom(assumptions.seed)
  const p50Path = buildDeterministicPath(assumptions.expectedReturn, annualContribution)

  for (let year = assumptions.startYear; year <= assumptions.targetYear; year += 1) {
    snapshots.set(year, [])
  }

  for (let simulation = 0; simulation < assumptions.simulations; simulation += 1) {
    let balance = assumptions.currentEarmarkedCapital

    for (let year = assumptions.startYear; year <= assumptions.targetYear; year += 1) {
      if (year === assumptions.startYear) {
        snapshots.get(year)?.push(balance)
        continue
      }

      const annualReturn = clamp(
        assumptions.expectedReturn + normalRandom(rng) * assumptions.returnVolatility,
        -0.25,
        0.25
      )
      balance = balance * (1 + annualReturn) + annualContribution
      snapshots.get(year)?.push(balance)
    }
  }

  return Array.from(snapshots.keys()).map((year) => {
    const values = [...(snapshots.get(year) ?? [])].sort((a, b) => a - b)
    return {
      date: new Date(year, 0, 1),
      year,
      p0: roundCurrency(percentile(values, 0)),
      p10: roundCurrency(percentile(values, 10)),
      p50: roundCurrency(p50Path.get(year) ?? 0),
      p90: roundCurrency(percentile(values, 90)),
      annualContribution: year === assumptions.startYear ? 0 : roundCurrency(annualContribution),
      targetAmount: assumptions.futureEducationTarget,
    }
  })
}

export const EDUCATION_CASHFLOW_SCHEDULE = buildEducationCashflowSchedule()
export const EDUCATION_DCF_COMPONENTS = buildEducationDcfComponents()
export const EDUCATION_TARGET_2038 = EDUCATION_DCF_COMPONENTS.futureTarget
export const EDUCATION_PRESENT_VALUE_TARGET = EDUCATION_DCF_COMPONENTS.presentValueTarget
export const EDUCATION_CURRENT_EARMARKED = EDUCATION_DCF_COMPONENTS.currentEarmarked
export const EDUCATION_PRESENT_VALUE_GAP = EDUCATION_DCF_COMPONENTS.presentValueGap
export const EDUCATION_REQUIRED_ANNUAL_CONTRIBUTION =
  EDUCATION_DCF_COMPONENTS.requiredAnnualContribution
export const EDUCATION_MONTE_CARLO_POINTS = buildEducationMonteCarloPoints()
export const EDUCATION_DCF_FORECAST = buildEducationDcfForecast()
