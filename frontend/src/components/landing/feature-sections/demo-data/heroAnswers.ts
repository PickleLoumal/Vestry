import {
  type AttributedDemoEvidence,
  type AttributedDemoInline,
  createAttributedDemoAnswer,
} from './attributedDemoAnswer'

const money = (
  evidenceId: string,
  label: string,
  displayValue: string,
  decimalValue: string,
  source: AttributedDemoEvidence['source'],
  toolName: string,
  locator: string,
  calculationMethod?: string
): AttributedDemoEvidence => ({
  evidenceId,
  label,
  displayValue,
  decimalValue,
  dimension: 'currency',
  canonicalUnit: 'HKD',
  currency: 'HKD',
  source,
  toolName,
  locator,
  temporalScope: 'as_at_2026-06-08',
  calculationMethod,
})

const value = (evidence: AttributedDemoEvidence, strong = false): AttributedDemoInline => ({
  evidence,
  marks: strong ? ['strong'] : [],
})

const TOKYO = {
  liquid: money(
    'tokyo_liquid',
    'Current liquid balance',
    'HK$214,600',
    '214600',
    'quant',
    'get_net_worth',
    'net_worth.liquid_assets'
  ),
  reserve: money(
    'tokyo_reserve',
    'Three-month reserve floor',
    'HK$97,200',
    '97200',
    'calc',
    'survival_runway',
    'runway.reserve_floor',
    'three months × monthly spending'
  ),
  headroom: money(
    'tokyo_headroom',
    'Deployable headroom',
    'HK$117,400',
    '117400',
    'calc',
    'get_net_worth',
    'net_worth.deployable_headroom',
    'liquid balance − reserve floor'
  ),
  budget: money(
    'tokyo_budget',
    'Planned ten-day Tokyo budget',
    'HK$27,800',
    '27800',
    'scout',
    'travel_destination_cost_search',
    'travel.tokyo.standard.total'
  ),
  postTrip: money(
    'tokyo_post_trip',
    'Post-trip liquid balance',
    'HK$186,800',
    '186800',
    'calc',
    'travel_budget_builder',
    'travel.tokyo.standard.post_trip_liquid',
    'current liquid − planned trip cost'
  ),
  runway: {
    evidenceId: 'tokyo_runway',
    label: 'Post-trip zero-income runway',
    displayValue: '5.8 months',
    decimalValue: '5.8',
    dimension: 'duration',
    canonicalUnit: 'month',
    source: 'calc',
    toolName: 'survival_runway',
    locator: 'travel.tokyo.standard.runway_months',
    calculationMethod: 'post-trip liquid ÷ monthly spending',
  } satisfies AttributedDemoEvidence,
}

export const DEMO_TOKYO_QUESTION = 'Can I afford ten days in Tokyo this March?'

export const DEMO_TOKYO_ANSWER = createAttributedDemoAnswer({
  id: 'tokyo_affordability',
  blocks: [
    { type: 'heading', level: 1, inlines: ['Tokyo affordability'] },
    {
      type: 'notice',
      tone: 'info',
      claimType: 'comparative',
      inlines: [
        { text: 'Proceed. ', marks: ['strong'] },
        'The planned ',
        value(TOKYO.budget),
        ' trip remains inside the ',
        value(TOKYO.headroom),
        ' deployable headroom.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Reserve impact'] },
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'Starting from ',
        value(TOKYO.liquid),
        ' in liquid assets, the trip leaves ',
        value(TOKYO.postTrip, true),
        ' and preserves the ',
        value(TOKYO.reserve),
        ' reserve floor.',
      ],
    },
    {
      type: 'paragraph',
      inlines: [
        'The resulting zero-income runway is ',
        value(TOKYO.runway),
        '. Lock flights and accommodation first, then manage the remaining budget with a daily ceiling.',
      ],
    },
  ],
})

const CASH = {
  idle: money(
    'cash_idle',
    'Idle non-interest-bearing cash',
    'HK$185,000',
    '185000',
    'quant',
    'get_net_worth',
    'net_worth.idle_cash'
  ),
  reserve: money(
    'cash_reserve',
    'Three-month reserve',
    'HK$97,200',
    '97200',
    'calc',
    'survival_runway',
    'cash.reserve_floor',
    'three months × monthly spending'
  ),
  deployable: money(
    'cash_deployable',
    'Deployable surplus',
    'HK$87,800',
    '87800',
    'calc',
    'get_net_worth',
    'cash.deployable_surplus',
    'idle cash − reserve floor'
  ),
  deposit: money(
    'cash_deposit_tranche',
    'Twelve-month deposit tranche',
    'HK$52,000',
    '52000',
    'calc',
    'cash_allocation_builder',
    'cash_plan.deposit_tranche'
  ),
  index: money(
    'cash_index_tranche',
    'Broad-market index tranche',
    'HK$35,800',
    '35800',
    'calc',
    'cash_allocation_builder',
    'cash_plan.index_tranche'
  ),
  rate: {
    evidenceId: 'cash_deposit_rate',
    label: 'HK 12-month time-deposit rate',
    displayValue: '2.85%',
    decimalValue: '2.85',
    dimension: 'percentage',
    canonicalUnit: 'percent',
    source: 'scout',
    toolName: 'market_rate_search',
    locator: 'market_rates.hkd_time_deposit_12m',
    sourceTitle: 'Hong Kong Monetary Authority',
    sourceUri: 'https://www.hkma.gov.hk',
  } satisfies AttributedDemoEvidence,
}

export const DEMO_CASH_QUESTION = 'How should I deploy my idle cash?'

export const DEMO_CASH_ANSWER = createAttributedDemoAnswer({
  id: 'idle_cash_plan',
  blocks: [
    { type: 'heading', level: 1, inlines: ['Idle cash deployment'] },
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'You hold ',
        value(CASH.idle),
        ' in idle cash; ',
        value(CASH.reserve, true),
        ' is the non-investable reserve floor.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Recommended allocation'] },
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'The deployable surplus is ',
        value(CASH.deployable),
        ': place ',
        value(CASH.deposit),
        ' in a twelve-month deposit at ',
        value(CASH.rate),
        ', and phase ',
        value(CASH.index),
        ' into a diversified index fund over three months.',
      ],
    },
    {
      type: 'list',
      ordered: true,
      items: [
        { inlines: ['Separate the reserve into an immediately callable account.'] },
        { inlines: ['Place the deposit tranche once the reserve transfer settles.'] },
        { inlines: ['Build the index position in three equal monthly instalments.'] },
      ],
    },
  ],
})
