import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'

const AFFORDABILITY_FACT_TIMESTAMP = '2026-06-08T09:30:00Z'

const affordabilityFact = (fact: Omit<FactRow, 'query_timestamp'>): FactRow => ({
  query_timestamp: AFFORDABILITY_FACT_TIMESTAMP,
  ...fact,
})

export const AFFORDABILITY_FACTS = {
  appleReserveIntact: affordabilityFact({
    id: 'demo-afford-apple-reserve-intact',
    source: 'calc',
    kind: 'simulation',
    label: 'Liquid reserve after Apple Vision Pro purchase',
    display_value: '89.4%',
    numeric_value: 89.4,
    unit: '%',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.liquid_reserve_after_purchase_pct',
    calculation_method: 'post_spend_liquid_assets / starting_liquid_assets',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Liquid assets after purchase',
    },
  }),
  appleEmergencyCoverage: affordabilityFact({
    id: 'demo-afford-apple-emergency-coverage',
    source: 'calc',
    kind: 'simulation',
    label: 'Emergency coverage after Apple Vision Pro purchase',
    display_value: '15.1 months',
    numeric_value: 15.1,
    unit: 'months',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.post_spend_emergency_coverage_months',
    calculation_method: 'post_spend_liquid_assets / average_monthly_burn',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Emergency runway after cash drain',
    },
  }),
  appleRecoveryTime: affordabilityFact({
    id: 'demo-afford-apple-recovery-time',
    source: 'calc',
    kind: 'simulation',
    label: 'Recovery time after Apple Vision Pro purchase',
    display_value: '4.2 months',
    numeric_value: 4.2,
    unit: 'months',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.recovery_months',
    calculation_method: 'purchase_amount / monthly_savings_capacity',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Savings needed to rebuild cash',
    },
  }),
  appleConcentrationRatio: affordabilityFact({
    id: 'demo-afford-apple-concentration-ratio',
    source: 'calc',
    kind: 'ratio',
    label: 'Apple Vision Pro concentration ratio',
    display_value: '10.6%',
    numeric_value: 10.6,
    unit: '%',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.concentration_ratio',
    calculation_method: 'expense_amount / current_net_worth',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Purchase size relative to net worth',
    },
  }),
  homeSavingsRateAfter: affordabilityFact({
    id: 'demo-afford-home-savings-rate-after',
    source: 'calc',
    kind: 'ratio',
    label: 'Savings rate after home move',
    display_value: '31%',
    numeric_value: 31,
    unit: '%',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.savings_rate_pct',
    calculation_method: 'monthly_surplus_after_move / monthly_income',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Monthly cash-flow simulation',
    },
  }),
  homeFixedCostDrag: affordabilityFact({
    id: 'demo-afford-home-fixed-cost-drag',
    source: 'calc',
    kind: 'ratio',
    label: 'Fixed-cost drag after home move',
    display_value: '69%',
    numeric_value: 69,
    unit: '%',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.fixed_cost_share_pct',
    calculation_method: 'fixed_monthly_obligations / monthly_income',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Rent replaced by larger mortgage payment',
    },
  }),
  homeEmergencyRunway: affordabilityFact({
    id: 'demo-afford-home-emergency-runway',
    source: 'calc',
    kind: 'simulation',
    label: 'Emergency runway after home move',
    display_value: '3.4 months',
    numeric_value: 3.4,
    unit: 'months',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.emergency_runway_months',
    calculation_method: 'post_down_payment_liquid_assets / after_move_monthly_burn',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Reserve coverage after down payment',
    },
  }),
}

export type AffordabilityFactName = keyof typeof AFFORDABILITY_FACTS

const affordabilityVerification = (fact: FactRow): VerifiedClaim => ({
  fact_id: fact.id,
  label: fact.label,
  source: fact.source as 'quant' | 'calc' | 'scout',
  display_value: fact.display_value,
  numeric_value: fact.numeric_value ?? null,
  unit: fact.unit ?? null,
  match_type: 'exact',
  confidence: 1,
  tooltip: `Matches ${fact.tool_name ?? 'calculation'} output exactly`,
})

export const AFFORDABILITY_VERIFICATIONS: Record<AffordabilityFactName, VerifiedClaim> = {
  appleReserveIntact: affordabilityVerification(AFFORDABILITY_FACTS.appleReserveIntact),
  appleEmergencyCoverage: affordabilityVerification(AFFORDABILITY_FACTS.appleEmergencyCoverage),
  appleRecoveryTime: affordabilityVerification(AFFORDABILITY_FACTS.appleRecoveryTime),
  appleConcentrationRatio: affordabilityVerification(AFFORDABILITY_FACTS.appleConcentrationRatio),
  homeSavingsRateAfter: affordabilityVerification(AFFORDABILITY_FACTS.homeSavingsRateAfter),
  homeFixedCostDrag: affordabilityVerification(AFFORDABILITY_FACTS.homeFixedCostDrag),
  homeEmergencyRunway: affordabilityVerification(AFFORDABILITY_FACTS.homeEmergencyRunway),
}

export const APPLE_VISION_SOURCE_STACK = ['apple.com', 'fortress.com.hk', 'price.com.hk'] as const

export const APPLE_VISION_SOURCE_COUNT = 4

export type AppleVisionImpactRow = {
  label: string
  before?: string
  after: string
  note: string
  noteAmount?: string
  money?: boolean
}

export const APPLE_VISION_IMPACT_ROWS: AppleVisionImpactRow[] = [
  {
    label: 'Liquid assets',
    before: '548,000',
    after: '490,002',
    note: 'Immediate cash drain',
    noteAmount: '57,998',
    money: true,
  },
  {
    label: 'Emergency coverage',
    before: '16.9 months',
    after: '15.1 months',
    note: 'Runway based on current burn rate',
  },
  {
    label: 'Net-burn runway',
    before: 'stable',
    after: 'stable',
    note: 'No monthly recurring expense added',
  },
  {
    label: 'Recovery time',
    after: '4.2 mo',
    note: 'Months of savings needed to restore cash',
  },
  {
    label: 'Concentration ratio',
    after: '10.6%',
    note: 'Two purchases as a share of current net worth',
  },
]

export type HomeMoveStatRow = {
  label: string
  before: string
  after: string
  note?: string
  meta?: { label: string; before: string; after: string }
  money?: boolean
}

export const HOME_MOVE_STAT_ROWS: HomeMoveStatRow[] = [
  {
    label: 'Monthly surplus',
    before: '43,500',
    after: '23,500',
    meta: { label: 'Savings rate', before: '58%', after: '31%' },
    money: true,
  },
  {
    label: 'Fixed-cost drag',
    before: '42%',
    after: '69%',
    note: 'rent replaced by a larger mortgage',
  },
  {
    label: 'Emergency runway',
    before: '12.0 mo',
    after: '3.4 mo',
    note: 'after the down-payment outlay',
  },
]
