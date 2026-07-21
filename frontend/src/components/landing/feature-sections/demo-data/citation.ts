import {
  type AttributedDemoEvidence,
  type AttributedDemoInline,
  createAttributedDemoAnswer,
} from './attributedDemoAnswer'

const financialEvidence = (
  evidenceId: string,
  label: string,
  displayValue: string,
  decimalValue: string,
  locator: string,
  options: Partial<AttributedDemoEvidence> = {}
): AttributedDemoEvidence => ({
  evidenceId,
  label,
  displayValue,
  decimalValue,
  dimension: 'currency',
  canonicalUnit: 'HKD',
  currency: 'HKD',
  source: 'quant',
  toolName: 'get_net_worth',
  locator,
  temporalScope: 'as_at_2026-06-08',
  ...options,
})

const CHECKUP_EVIDENCE = {
  totalAssets: financialEvidence(
    'total_assets',
    'Total assets',
    'HK$18,450,000',
    '18450000',
    'net_worth.total_assets'
  ),
  liquid: financialEvidence(
    'liquid',
    'Liquid assets',
    'HK$5,880,000',
    '5880000',
    'net_worth.liquid_assets'
  ),
  invested: financialEvidence(
    'invested',
    'Invested assets',
    'HK$12,570,000',
    '12570000',
    'net_worth.invested_assets'
  ),
  liabilities: financialEvidence(
    'liabilities',
    'Total liabilities',
    'HK$650,000',
    '650000',
    'net_worth.total_liabilities'
  ),
  netWorth: financialEvidence(
    'net_worth',
    'Net worth',
    'HK$17,800,000',
    '17800000',
    'net_worth.net_worth',
    {
      source: 'calc',
      calculationMethod: 'total assets − total liabilities',
    }
  ),
  income: financialEvidence(
    'income',
    'Average monthly income',
    'HK$380,000',
    '380000',
    'cash_flow.average_monthly_income',
    {
      toolName: 'get_income_statement',
      temporalScope: '2025-12/2026-05',
    }
  ),
  spend: financialEvidence(
    'spend',
    'Average monthly spending',
    'HK$162,000',
    '162000',
    'cash_flow.average_monthly_spending',
    { toolName: 'get_burn_rate', temporalScope: '2025-12/2026-05' }
  ),
  netFlow: financialEvidence(
    'net_flow',
    'Average monthly net cash flow',
    'HK$218,000',
    '218000',
    'cash_flow.average_monthly_net',
    {
      source: 'calc',
      toolName: 'get_income_statement',
      temporalScope: '2025-12/2026-05',
      calculationMethod: 'income − spending',
    }
  ),
  savingsRate: {
    evidenceId: 'savings_rate_percent',
    label: 'Savings rate',
    displayValue: '57.4%',
    decimalValue: '57.4',
    dimension: 'percentage',
    canonicalUnit: 'percent',
    source: 'calc',
    toolName: 'get_savings_rate',
    locator: 'metrics.savings_rate_percent',
    temporalScope: '2025-12/2026-05',
    calculationMethod: 'net cash flow ÷ income',
  } satisfies AttributedDemoEvidence,
  trailingSpend: financialEvidence(
    'exp_3m',
    'Trailing three-month expenditure',
    'HK$486,000',
    '486000',
    'expense_breakdown.total',
    { toolName: 'get_expense_breakdown', temporalScope: '2026-03/2026-05' }
  ),
  travel: financialEvidence(
    'travel_3m',
    'Travel spending',
    'HK$185,000',
    '185000',
    'expense_breakdown.categories.travel',
    { toolName: 'get_expense_breakdown', temporalScope: '2026-03/2026-05' }
  ),
  housing: financialEvidence(
    'housing_3m',
    'Housing spending',
    'HK$120,000',
    '120000',
    'expense_breakdown.categories.housing',
    { toolName: 'get_expense_breakdown', temporalScope: '2026-03/2026-05' }
  ),
  dining: financialEvidence(
    'dining_3m',
    'Food and dining spending',
    'HK$68,000',
    '68000',
    'expense_breakdown.categories.dining',
    { toolName: 'get_expense_breakdown', temporalScope: '2026-03/2026-05' }
  ),
  fitness: financialEvidence(
    'fitness_3m',
    'Health and fitness spending',
    'HK$28,500',
    '28500',
    'expense_breakdown.categories.health_fitness',
    { toolName: 'get_expense_breakdown', temporalScope: '2026-03/2026-05' }
  ),
  juneMtd: financialEvidence(
    'june_mtd',
    'June month-to-date spending',
    'HK$42,150',
    '42150',
    'budget_status.month_to_date_spending',
    { toolName: 'get_budget_status', temporalScope: '2026-06-01/2026-06-08' }
  ),
  runway: {
    evidenceId: 'runway_zero',
    label: 'Zero-income runway',
    displayValue: '36.3 months',
    decimalValue: '36.3',
    dimension: 'duration',
    canonicalUnit: 'month',
    source: 'calc',
    toolName: 'survival_runway',
    locator: 'runway.zero_income_months',
    calculationMethod: 'liquid assets ÷ monthly spending',
  } satisfies AttributedDemoEvidence,
  reserveStandard: {
    evidenceId: 'buffer_norm',
    label: 'Conventional emergency-fund standard',
    displayValue: '3–6 months',
    source: 'web',
    toolName: 'web_search',
    locator: 'guidance.emergency_fund_months',
    sourceTitle: 'Emergency-fund guidance',
  } satisfies AttributedDemoEvidence,
  depositRate: {
    evidenceId: 'deposit_rate',
    label: 'HK 12-month time-deposit benchmark rate',
    displayValue: '3.45%',
    decimalValue: '3.45',
    dimension: 'percentage',
    canonicalUnit: 'percent',
    source: 'scout',
    toolName: 'market_rate_search',
    locator: 'market_rates.hkd_time_deposit_12m',
    sourceTitle: 'Hong Kong Monetary Authority',
    sourceUri: 'https://www.hkma.gov.hk',
    temporalScope: '2026-06',
  } satisfies AttributedDemoEvidence,
} as const

const value = (evidence: AttributedDemoEvidence, strong = false): AttributedDemoInline => ({
  evidence,
  marks: strong ? ['strong'] : [],
})

export const DEMO_CHECKUP_ANSWER = createAttributedDemoAnswer({
  id: 'financial_diagnostic',
  blocks: [
    { type: 'heading', level: 1, inlines: ['Financial diagnostic'] },
    {
      type: 'paragraph',
      inlines: [
        'This report integrates six months of ledger history with the current balance sheet, applying cash-flow analysis, burn-rate modelling, and reserve assessment.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Balance sheet'] },
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'Total assets stand at ',
        value(CHECKUP_EVIDENCE.totalAssets),
        ', including ',
        value(CHECKUP_EVIDENCE.liquid),
        ' in liquid assets and ',
        value(CHECKUP_EVIDENCE.invested),
        ' in invested holdings. Against ',
        value(CHECKUP_EVIDENCE.liabilities),
        ' of liabilities, net worth is ',
        value(CHECKUP_EVIDENCE.netWorth, true),
        '.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Cash flow and savings rate'] },
    {
      type: 'paragraph',
      claimType: 'derived',
      inlines: [
        'Average monthly income of ',
        value(CHECKUP_EVIDENCE.income),
        ' against spending of ',
        value(CHECKUP_EVIDENCE.spend),
        ' produces ',
        value(CHECKUP_EVIDENCE.netFlow),
        ' in monthly net cash flow and a ',
        value(CHECKUP_EVIDENCE.savingsRate, true),
        ' savings rate.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Expenditure analysis'] },
    {
      type: 'paragraph',
      inlines: [
        'Trailing three-month expenditure was ',
        value(CHECKUP_EVIDENCE.trailingSpend),
        ': travel ',
        value(CHECKUP_EVIDENCE.travel),
        ', housing ',
        value(CHECKUP_EVIDENCE.housing),
        ', dining ',
        value(CHECKUP_EVIDENCE.dining),
        ', and health and fitness ',
        value(CHECKUP_EVIDENCE.fitness),
        '. June month-to-date spending is ',
        value(CHECKUP_EVIDENCE.juneMtd),
        '.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Reserve adequacy'] },
    {
      type: 'paragraph',
      claimType: 'comparative',
      status: 'supported_external',
      inlines: [
        'Liquid assets support a ',
        value(CHECKUP_EVIDENCE.runway, true),
        ' zero-income runway, far above the conventional ',
        value(CHECKUP_EVIDENCE.reserveStandard),
        ' reserve range. The surplus is safe but creates capital drag.',
      ],
    },
    { type: 'heading', level: 2, inlines: ['Strategic recommendations'] },
    {
      type: 'list',
      ordered: true,
      items: [
        {
          claimType: 'comparative',
          inlines: [
            { text: 'Capital redeployment. ', marks: ['strong'] },
            'The ',
            value(CHECKUP_EVIDENCE.runway),
            ' runway sits far above the ',
            value(CHECKUP_EVIDENCE.reserveStandard),
            ' reserve range, leaving capacity to redeploy some excess cash.',
          ],
        },
        {
          claimType: 'numeric',
          inlines: [
            { text: 'Use systematic allocation. ', marks: ['strong'] },
            'HK time deposits currently yield ',
            value(CHECKUP_EVIDENCE.depositRate),
            ', while diversified index holdings can serve longer horizons.',
          ],
        },
        {
          inlines: [
            { text: 'Maintain a review cadence. ', marks: ['strong'] },
            'Reconcile positions weekly against the monthly budget before discretionary spending compounds.',
          ],
        },
      ],
    },
  ],
})

export const SPOTLIGHT_ANSWER_TYPOGRAPHY = [
  '[&_p]:!text-[13px] [&_p]:!leading-[1.55] [&_p]:!mb-2.5 [&_p]:!text-zinc-300',
  '[&_li]:!text-[13px] [&_li]:!leading-[1.55] [&_li]:!text-zinc-300',
  '[&_ul]:!my-2.5 [&_ol]:!my-2.5 [&_ul]:!space-y-1.5 [&_ol]:!space-y-1.5',
  '[&_h1]:!text-[18px] [&_h1]:!mb-3 [&_h1]:!text-white',
  '[&_h2]:!text-[14px] [&_h2]:!mt-5 [&_h2]:!mb-2 [&_h2]:!text-zinc-100',
  '[&_h3]:!text-[13px] [&_h3]:!mt-4 [&_h3]:!mb-2 [&_h3]:!text-zinc-200',
  '[&_strong]:!text-white',
  '[&_button]:!text-zinc-200',
].join(' ')

export const SPOTLIGHT_STATIC_CARDS = [
  { evidenceId: 'liquid', className: 'left-[-210px] top-[48px] scale-100' },
  { evidenceId: 'invested', className: 'right-[-178px] top-[156px] scale-100' },
  { evidenceId: 'fitness_3m', className: 'left-[96px] top-[486px] scale-100' },
] as const

export const LEDGER_ADVANTAGE_POINTS = [
  {
    title: 'Complete context',
    body: 'Vestry consolidates financial facts, goals, account roles, and tax rules into a single ledger state, giving the model clear and complete boundaries.',
  },
  {
    title: 'Efficient prompts',
    body: 'The ledger isolates only the facts relevant to the current task. This minimizes prompt clutter and hallucination risks, while avoiding the cost of sending years of raw transaction history to the model.',
  },
  {
    title: 'Deterministic validation',
    body: 'Model outputs must compile directly into ledger operations. These operations then pass through deterministic validation checks to enforce permissions, resolve conflicts, and maintain audit integrity.',
  },
  {
    title: 'Persistent context',
    body: 'Vestry logs the context of every financial decision, capturing the underlying assumptions, why you accepted or ignored recommendations, and how multi-step plans should run.',
  },
  {
    title: 'Scale without runaway costs',
    body: 'As the ledger and decision history grow, the platform optimizes task routing, context reuse, and model selection. This structure makes the system more reliable over time, without causing token usage and compute costs to spike.',
  },
] as const
