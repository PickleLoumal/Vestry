import { createAttributedDemoAnswer } from './attributedDemoAnswer'

const appleReserveIntact = {
  evidenceId: 'demo_afford_apple_reserve_intact',
  label: 'Liquid reserve after Apple Vision Pro purchase',
  displayValue: '89.4%',
  decimalValue: '89.4',
  dimension: 'percentage' as const,
  canonicalUnit: 'percent',
  source: 'calc' as const,
  toolName: 'quant_simulate_spending',
  locator: 'simulation.liquid_reserve_after_purchase_pct',
  calculationMethod: 'post-spend liquid assets ÷ starting liquid assets',
}

const appleEmergencyCoverage = {
  evidenceId: 'demo_afford_apple_emergency_coverage',
  label: 'Emergency coverage after Apple Vision Pro purchase',
  displayValue: '15.1 months',
  decimalValue: '15.1',
  dimension: 'duration' as const,
  canonicalUnit: 'month',
  source: 'calc' as const,
  toolName: 'quant_simulate_spending',
  locator: 'simulation.post_spend_emergency_coverage_months',
  calculationMethod: 'post-spend liquid assets ÷ average monthly burn',
}

const appleConcentrationRatio = {
  evidenceId: 'demo_afford_apple_concentration_ratio',
  label: 'Apple Vision Pro concentration ratio',
  displayValue: '10.6%',
  decimalValue: '10.6',
  dimension: 'percentage' as const,
  canonicalUnit: 'percent',
  source: 'calc' as const,
  toolName: 'quant_simulate_spending',
  locator: 'simulation.concentration_ratio',
  calculationMethod: 'expense amount ÷ current net worth',
}

const appleRecoveryTime = {
  evidenceId: 'demo_afford_apple_recovery_time',
  label: 'Recovery time after Apple Vision Pro purchase',
  displayValue: '4.2 months',
  decimalValue: '4.2',
  dimension: 'duration' as const,
  canonicalUnit: 'month',
  source: 'calc' as const,
  toolName: 'quant_simulate_spending',
  locator: 'simulation.recovery_months',
  calculationMethod: 'purchase amount ÷ monthly savings capacity',
}

export const APPLE_AFFORDABILITY_ANSWER = createAttributedDemoAnswer({
  id: 'apple_vision_affordability',
  blocks: [
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'After the purchase, liquid reserves remain ',
        { evidence: appleReserveIntact, marks: ['strong'] },
        ' intact and emergency coverage remains at ',
        { evidence: appleEmergencyCoverage, marks: ['strong'] },
        '. The purchase is ',
        { evidence: appleConcentrationRatio, marks: ['strong'] },
        ' of current net worth and takes ',
        { evidence: appleRecoveryTime, marks: ['strong'] },
        ' to rebuild.',
      ],
    },
    {
      type: 'paragraph',
      inlines: [
        'That is a contained one-time shock, not a free purchase: proceed only if the next two months do not already need that cash.',
      ],
    },
  ],
})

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
