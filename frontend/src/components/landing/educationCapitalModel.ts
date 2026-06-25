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

/**
 * Honest re-valuation of the education goal — the figures the methodology paper
 * (`docs/research/2026-06-20-education-funding-methodology/PAPER-draft-v3.md`)
 * derives once the single-bullet demo above is replaced by a dated, full-horizon
 * (2026–2045) liability ladder and a live glide-path Monte Carlo.
 *
 * Every number here is COMPUTED OUTPUT of the verified companion scripts, not a
 * frontend estimate — kept as constants so the card cannot silently drift from
 * the audited engine:
 *   • deterministic ladder/PV/funded-ratio → `worked_example_cashflows.py`
 *   • success probability / confidence thresholds → `monte_carlo_engine.py`
 *     (seed 20,260,621, 20,000 paths)
 * Both reproduce byte-identically and passed the Stage 4.5 integrity check.
 */
export const EDUCATION_HONEST = {
  // — Funded ratio: the demo's "94%" vs the honest full-horizon ladder —
  naiveFundedRatio: 0.936,
  honestFundedRatio: 0.838, // base case, real ladder @4.5%
  fundedDropPts: 9.8,
  // Attribution of the 9.8pt drop (PAPER §6.1, arithmetic-verified):
  undercountSharePct: 83, // too-low / horizon-truncated target
  misdatingSharePct: 17, // discounting flows at the wrong dates
  // — Valuation (base case, HKD) —
  naiveTargetFutureValue: 17_400_000,
  realNominalLiability: 19_103_220,
  realPresentValue: 11_460_844, // @4.5%, full 2026–2045 ladder
  earmarked: 9_600_000,
  presentValueGap: 1_860_844,
  // — Contributions & funding confidence (Monte Carlo) —
  requiredLevelContribution: 184_000, // deterministic "fully funded" level
  successAtRequired: 0.559, // P(every bill paid) at HK$184k/yr
  goalCompletionMean: 0.903,
  successMinusOnePoint: 0.42, // success when expected return −1pp
  contributionFor80: 409_854,
  contributionFor90: 571_378,
  // — Peak-year liquidity (invisible to a bullet model) —
  peakYear: 2042,
  peakOutflowBase: 2_337_859,
  peakOutflowElite: 3_323_427,
  // — Provenance —
  horizonStart: 2026,
  horizonEnd: 2045,
  discountRate: 0.045,
  monteCarloPaths: 20_000,
} as const

/** Price-of-confidence ladder: annual contribution required for each success tier. */
export const EDUCATION_CONFIDENCE_LADDER: {
  label: string
  detail: string
  successPct: number
  contribution: number
  alarm?: boolean
}[] = [
  {
    label: 'Deterministic “required”',
    detail: 'funded on paper',
    successPct: EDUCATION_HONEST.successAtRequired * 100,
    contribution: EDUCATION_HONEST.requiredLevelContribution,
    alarm: true,
  },
  {
    label: '80% confidence',
    detail: 'meets every bill in 4 of 5 futures',
    successPct: 80,
    contribution: EDUCATION_HONEST.contributionFor80,
  },
  {
    label: '90% confidence',
    detail: 'meets every bill in 9 of 10 futures',
    successPct: 90,
    contribution: EDUCATION_HONEST.contributionFor90,
  },
]

/**
 * Audited base-case liability ladder (HKD nominal), 2026–2045 — the real
 * per-year tuition outflow for two children through HKIS K-12 + a US-average
 * university pool, escalated at 4%/5%. These are the exact figures emitted by
 * the verified `worked_example_cashflows.py` (Stage 4.5 integrity PASS) and are
 * what the bullet model truncates at 2038. Excludes the refundable debenture.
 */
export const EDUCATION_BASE_LIABILITY: Record<number, number> = {
  2026: 271_100,
  2027: 266_344,
  2028: 276_998,
  2029: 591_155,
  2030: 599_202,
  2031: 623_170,
  2032: 664_419,
  2033: 690_996,
  2034: 718_636,
  2035: 805_737,
  2036: 837_966,
  2037: 871_485,
  2038: 951_333,
  2039: 1_504_458,
  2040: 1_574_734,
  2041: 1_648_326,
  2042: 2_337_859,
  2043: 1_227_376,
  2044: 1_288_745,
  2045: 1_353_182,
}

export type EducationLiabilityCurrencySplit = {
  hkdVal: number
  usdVal: number
}

export function splitEducationLiabilityByCurrency(
  year: number,
  totalVal: number
): EducationLiabilityCurrencySplit {
  if (year <= 2037) return { hkdVal: totalVal, usdVal: 0 }
  if (year === 2038) return { hkdVal: 450_000, usdVal: totalVal - 450_000 }
  if (year === 2039) return { hkdVal: 470_000, usdVal: totalVal - 470_000 }
  if (year === 2040) return { hkdVal: 490_000, usdVal: totalVal - 490_000 }
  if (year === 2041) return { hkdVal: 510_000, usdVal: totalVal - 510_000 }
  return { hkdVal: 0, usdVal: totalVal }
}

const HONEST_HORIZON_START = 2026
const HONEST_HORIZON_END = 2045
const HONEST_A0 = 9_600_000
const HONEST_CONTRIBUTION = 184_000
const HONEST_SAVE_UNTIL = 2038 // contribute 2026–2038 inclusive
const HONEST_COST_SIGMA = 0.12
const HONEST_SIMULATIONS = 4_000
const HONEST_SEED = 20_260_621

/**
 * Glide-path stage (μ, σ) keyed to years remaining until the 2042 spending peak
 * — de-risk as the bills approach. Mirrors `stage_mu_sigma` in the Python engine.
 */
function honestStageMuSigma(year: number): [number, number] {
  const yrs = 2042 - year
  if (yrs >= 13) return [0.06, 0.125]
  if (yrs >= 9) return [0.055, 0.105]
  if (yrs >= 6) return [0.0525, 0.0825]
  if (yrs >= 3) return [0.044, 0.055]
  if (yrs >= 1) return [0.04, 0.04]
  return [0.036, 0.03]
}

export type EducationHonestPathPoint = {
  date: Date
  year: number
  p0: number
  p10: number
  p50: number
  p90: number
  tuition: number
  contribution: number
}

/**
 * Honest full-horizon wealth-path Monte Carlo (2026–2045). A no-borrow pool:
 * each year the family adds its contribution and pays that year's tuition out of
 * the pool (only what cash is on hand — never below zero), then the residual
 * compounds at a glide-path stage return, while the whole ladder is scaled by a
 * per-path lognormal cost shock. This is the TS analogue of `monte_carlo_engine.py`;
 * the percentile bands show the pool rising while contributing, then being drawn
 * down through the 2039–2045 university years — the drawdown the bullet chart hid.
 */
export function buildEducationHonestPaths(): EducationHonestPathPoint[] {
  const years: number[] = []
  for (let y = HONEST_HORIZON_START; y <= HONEST_HORIZON_END; y += 1) years.push(y)

  const snapshots = new Map<number, number[]>(years.map((y) => [y, []]))
  const rng = createSeededRandom(HONEST_SEED)

  for (let sim = 0; sim < HONEST_SIMULATIONS; sim += 1) {
    const costMult = Math.exp(-0.5 * HONEST_COST_SIGMA ** 2 + normalRandom(rng) * HONEST_COST_SIGMA)
    let balance = HONEST_A0

    for (const year of years) {
      // Record the opening balance of each year: a clean 9.6M anchor at t0,
      // then each subsequent point is the prior year's closing (no double-count).
      snapshots.get(year)?.push(balance)
      const contribution = year <= HONEST_SAVE_UNTIL ? HONEST_CONTRIBUTION : 0
      const tuition = (EDUCATION_BASE_LIABILITY[year] ?? 0) * costMult
      const cashIn = balance + contribution
      const paid = Math.min(tuition, cashIn)
      const afterPay = cashIn - paid
      const [mu, sigma] = honestStageMuSigma(year)
      const ret = clamp(mu + normalRandom(rng) * sigma, -0.6, 0.6)
      balance = afterPay * (1 + ret)
    }
  }

  return years.map((year) => {
    const values = [...(snapshots.get(year) ?? [])].sort((a, b) => a - b)
    return {
      date: new Date(year, 0, 1),
      year,
      p0: roundCurrency(percentile(values, 0)),
      p10: roundCurrency(percentile(values, 10)),
      p50: roundCurrency(percentile(values, 50)),
      p90: roundCurrency(percentile(values, 90)),
      tuition: roundCurrency(EDUCATION_BASE_LIABILITY[year] ?? 0),
      contribution: year <= HONEST_SAVE_UNTIL ? HONEST_CONTRIBUTION : 0,
    }
  })
}

export type EducationHonestRollRow = {
  year: number
  opening: number
  contribution: number
  tuition: number
  growth: number
  closing: number
}

/**
 * Deterministic expected wealth path (stage μ, no volatility, mean costs) — the
 * "expected trajectory" that drives the roll-forward table: opening capital,
 * the annual top-up, tuition drawn down, glide-path growth, and the closing
 * balance. On the mean path the pool peaks ~2034 and is drawn to ~HK$2.2M by 2045.
 */
export function buildEducationHonestRollForward(
  annualContribution = HONEST_CONTRIBUTION
): EducationHonestRollRow[] {
  const rows: EducationHonestRollRow[] = []
  let balance = HONEST_A0
  for (let year = HONEST_HORIZON_START; year <= HONEST_HORIZON_END; year += 1) {
    const opening = balance
    const contribution = year <= HONEST_SAVE_UNTIL ? annualContribution : 0
    const tuition = EDUCATION_BASE_LIABILITY[year] ?? 0
    const afterPay = Math.max(0, opening + contribution - tuition)
    const [mu] = honestStageMuSigma(year)
    const growth = afterPay * mu
    balance = afterPay + growth
    rows.push({
      year,
      opening: roundCurrency(opening),
      contribution,
      tuition: roundCurrency(tuition),
      growth: roundCurrency(growth),
      closing: roundCurrency(balance),
    })
  }
  return rows
}

export const EDUCATION_HONEST_PATHS = buildEducationHonestPaths()
export const EDUCATION_HONEST_ROLLFORWARD = buildEducationHonestRollForward()
export const EDUCATION_90_CONFIDENCE_ROLLFORWARD = buildEducationHonestRollForward(
  EDUCATION_HONEST.contributionFor90
)

// ---------------------------------------------------------------------------
// Methodology exhibit constants — the paper-faithful inputs behind the five
// formal components. Source of truth: PAPER-draft-v3.md §4–§5 and the Stage 1
// research synthesis §1–§2. Every figure is a primary-sourced anchor or an
// audited companion-script output, kept as constants so the exhibit cannot
// drift from the engine.
// ---------------------------------------------------------------------------

/**
 * Two-sleeve, years-to-goal glide path (PAPER §4.2 table; JPMorgan 2026 LTCMA +
 * Vanguard VCMM Mar-2026). Each stage replaces the naive single 4.5%/5.5% pair
 * with an allocation and a (μ, σ) range; houses diverge on US equity by ≈2pp, so
 * μ/σ are ranges, not points. `mid` drives the stacked-area figure ordering.
 */
export type EducationGlideStage = {
  yearsToGoal: string
  equity: number
  bond: number
  cash: number
  mu: string
  sigma: string
  engineMu: number
  engineSigma: number
}

export const EDUCATION_GLIDE_PATH: EducationGlideStage[] = [
  {
    yearsToGoal: '13+',
    equity: 85,
    bond: 12,
    cash: 3,
    mu: '5.5–6.5%',
    sigma: '12–13%',
    engineMu: 0.06,
    engineSigma: 0.125,
  },
  {
    yearsToGoal: '9–12',
    equity: 70,
    bond: 25,
    cash: 5,
    mu: '5.0–6.0%',
    sigma: '9–11%',
    engineMu: 0.055,
    engineSigma: 0.105,
  },
  {
    yearsToGoal: '6–8',
    equity: 55,
    bond: 38,
    cash: 7,
    mu: '5.0–5.5%',
    sigma: '7.5–9%',
    engineMu: 0.0525,
    engineSigma: 0.0825,
  },
  {
    yearsToGoal: '3–5',
    equity: 35,
    bond: 45,
    cash: 20,
    mu: '4.0–4.8%',
    sigma: '5–6%',
    engineMu: 0.044,
    engineSigma: 0.055,
  },
  {
    yearsToGoal: '1–2',
    equity: 18,
    bond: 42,
    cash: 40,
    mu: '3.5–4.5%',
    sigma: '3.5–4.5%',
    engineMu: 0.04,
    engineSigma: 0.04,
  },
  {
    yearsToGoal: '0 / paying',
    equity: 10,
    bond: 30,
    cash: 60,
    mu: '3.2–4.0%',
    sigma: '2.5–3.5%',
    engineMu: 0.036,
    engineSigma: 0.03,
  },
]

/** Two ring-fenced, independently glided sleeves (PAPER §4.2; Das et al. 2010). */
export type EducationSleeve = {
  id: 'A' | 'B'
  name: string
  currency: string
  window: string
  posture: string
  note: string
}

export const EDUCATION_SLEEVES: EducationSleeve[] = [
  {
    id: 'A',
    name: 'HKIS K-12',
    currency: 'HKD',
    window: '2026–2041',
    posture: 'Low equity · cash-flow matched, held-to-maturity',
    note: 'Already partly in withdrawal — sits far down its glide today.',
  },
  {
    id: 'B',
    name: 'US university',
    currency: 'USD',
    window: '2038–2045',
    posture: 'Equity-heavy now · de-risks later via a rolling ladder',
    note: 'GBP (a UK pool) would be the genuine unhedged risk; the HKD peg makes USD a natural hedge.',
  },
]

/**
 * Savings feasibility (PAPER §5.6). Gap closed by a level annuity-due over the
 * 13-year pre-university build window; a growing annuity-due (q = 3%) lowers the
 * initial contribution. φ contrasts required vs an illustrative affordable rate.
 */
export const EDUCATION_FEASIBILITY = {
  gap: 1_860_844,
  requiredLevel: 184_000,
  requiredGrowing: 156_000,
  growthRate: 0.03,
  affordable: 240_000,
  phi: 1.3,
  buildYears: 13,
  fundingRate: 0.045,
} as const

/**
 * KaTeX source for each of the five components. Plain LaTeX strings; rendered
 * by `KatexBlock` in the exhibit. Keyed by component id so the figure, copy, and
 * equation stay aligned.
 */
export const EDUCATION_EQUATIONS: Record<'01' | '02' | '03' | '04' | '05', string[]> = {
  '01': [
    'L_t = \\sum_{k \\in K} \\ell_{k,0}\\,(1+g_k)^{t}\\,\\mathbf{1}\\!\\left[t \\in T_k\\right]',
    'PV_0(L) = \\sum_{t=0}^{T} \\frac{L_t}{(1+r_d)^{t}}',
    'FR_0 = \\frac{A_0}{PV_0(L)}',
  ],
  '02': [
    '\\max_{w}\\; \\mathbb{E}[Z] - \\frac{\\lambda}{2}\\,\\mathrm{Var}(Z)',
    'Z = R_A - k\\,\\frac{L_0}{A_0}\\,R_L',
  ],
  '03': [
    'C_{\\text{req}} = \\frac{G}{\\ddot{a}_{N|r}}',
    '\\ddot{a}_{N|r} = (1+r)\\,\\frac{1-(1+r)^{-N}}{r}',
    '\\varphi = \\frac{C_{\\text{aff}}}{C_{\\text{req}}}',
  ],
  '04': [
    'W_{t+1} = \\bigl(W_t + C_t - L_t\\bigr)\\bigl(1 + w(t)^{\\top} r_{t+1}\\bigr)',
    'P_{\\text{succ}} = \\frac{1}{M}\\sum_{j=1}^{M}\\mathbf{1}\\!\\left[\\min_{t}\\bigl(W^{(j)}_t + C_t - L^{(j)}_t\\bigr) \\geq 0\\right]',
    'H \\leq \\mu_P - z_\\alpha\\,\\sigma_P',
  ],
  '05': [
    'FR_t = \\frac{W_t}{PV_t\\!\\left(L_{\\geq t}\\right)}',
    '\\left[FR_{\\text{low}},\\; FR_{\\text{high}}\\right]',
  ],
}

/** Bedrock scholars behind the methodology (PAPER §2; references verified). */
export type EducationFoundation = {
  scholar: string
  year: string
  contribution: string
  venue: string
}

export const EDUCATION_FOUNDATIONS: EducationFoundation[] = [
  {
    scholar: 'Sharpe & Tint',
    year: '1990',
    contribution: 'Surplus optimization — imports the liability into the objective function',
    venue: 'J. Portfolio Management',
  },
  {
    scholar: 'Das, Markowitz, Scheid & Statman',
    year: '2010',
    contribution: 'Goal sub-portfolios stay aggregate mean-variance efficient',
    venue: 'J. Financial & Quantitative Analysis',
  },
  {
    scholar: 'Roy',
    year: '1952',
    contribution: 'Safety-first — minimize the probability of a disaster shortfall',
    venue: 'Econometrica',
  },
  {
    scholar: 'Estrada · Arnott et al.',
    year: '2013–14',
    contribution: 'The glidepath illusion — de-risking is contested, not automatic',
    venue: 'J. Portfolio Management',
  },
  {
    scholar: 'Frank & Blanchett',
    year: '2010',
    contribution: 'Magnitude-aware goal completion beats a binary success flag',
    venue: 'J. Financial Planning',
  },
  {
    scholar: 'Guyton & Klinger',
    year: '2006',
    contribution: 'Decision-rule guardrails turn a static plan into a controller',
    venue: 'J. Financial Planning',
  },
]

/**
 * Beyond the savings rate — the four planning layers a savings-only model omits
 * (PAPER §4.6). The protection layer carries the DIME/HLV insurance highlight —
 * the single largest gap in a savings-rate-only plan.
 */
export type EducationBeyondLayer = {
  layer: string
  title: string
  body: string
  insurance?: boolean
}

export const EDUCATION_BEYOND_SAVINGS: EducationBeyondLayer[] = [
  {
    layer: 'Capacity',
    title: 'Human capital is a bond-like asset',
    body: 'Vestry will model your future earning power as a bond-like asset. Since you can borrow for university but not for retirement, Vestry will sequence your goals dynamically, ensuring your education plan never compromises your broader balance sheet.',
  },
  {
    layer: 'Risk & robustness',
    title: 'Model the cost as a distribution',
    body: 'Vestry will treat education inflation not as a static flat rate, but as a fat-tailed distribution (where top-tier tuition can spike 8–15% in a single year). Guided by professional skill, Vestry will stress-test your plan against these tail risks.',
  },
  {
    layer: 'Protection & liquidity',
    title: 'DIME / HLV-sized term life',
    body: 'Vestry will calculate the exact term-life insurance required to guarantee your children’s education is fully funded even if the primary earner passes away or is disabled — securing the single largest vulnerability in a savings-rate-only model.',
    insurance: true,
  },
  {
    layer: 'Execution & governance',
    title: 'Fees, vehicles, and behavior',
    body: 'Since Hong Kong lacks a 529 tax wrapper, Vestry will guide you to avoid high-fee ILAS products and minimize drag. Guided by professional skill, Vestry will automate your savings escalation to close the gap between planning and action.',
  },
]

/** Provenance footer — primary data anchors, audited scripts, and FX. */
export const EDUCATION_PROVENANCE: string[] = [
  'HKIS Tuition & Fees 2026-27',
  'College Board · Trends in College Pricing 2025',
  'JPMorgan 2026 LTCMA · Vanguard VCMM (Mar 2026)',
  'worked_example_cashflows.py · monte_carlo_engine.py — seeded, byte-reproducible',
  'FX HK$7.8 / US$1',
]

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
