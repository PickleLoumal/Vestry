import type { AnalysisPart, FactRow, VerifiedClaim } from '@/shared/api/streaming'

const FACT_TIMESTAMP = '2026-06-08T09:30:00Z'

const dxFact = (
  fact: Omit<FactRow, 'query_timestamp'> & { query_timestamp?: string }
): FactRow => ({ query_timestamp: FACT_TIMESTAMP, ...fact })

export const DEMO_CHECKUP_FACTS: FactRow[] = [
  // Balance sheet — ledger reads
  dxFact({
    id: 'total_assets',
    source: 'quant',
    kind: 'metric',
    label: 'Total assets',
    display_value: 'HK$18,450,000',
    numeric_value: 18_450_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of asset account balances',
    fact_scope: 'user_financial',
    display_order: 1,
    metadata: {
      account_name: 'HSBC Premier Savings · SC Private Wealth · Citibank Wealth · Cash',
      period: 'As at Jun 8, 2026',
      account_count: 4,
    },
  }),
  dxFact({
    id: 'liquid',
    source: 'quant',
    kind: 'metric',
    label: 'Liquid assets (cash on hand)',
    display_value: 'HK$5,880,000',
    numeric_value: 5_880_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of cash and demand-deposit balances',
    fact_scope: 'user_financial',
    display_order: 2,
    metadata: {
      account_name: 'HSBC Premier Savings · Cash',
      period: 'As at Jun 8, 2026',
      account_count: 2,
    },
  }),
  dxFact({
    id: 'invested',
    source: 'quant',
    kind: 'metric',
    label: 'Invested assets (equities and bonds)',
    display_value: 'HK$12,570,000',
    numeric_value: 12_570_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of non-cash, interest-bearing balances',
    fact_scope: 'user_financial',
    display_order: 3,
    metadata: {
      account_name: 'SC Private Wealth',
      period: 'As at Jun 8, 2026',
    },
  }),
  dxFact({
    id: 'liabilities',
    source: 'quant',
    kind: 'metric',
    label: 'Total liabilities (cards and credit)',
    display_value: 'HK$650,000',
    numeric_value: 650_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of outstanding credit balances',
    fact_scope: 'user_financial',
    display_order: 4,
    metadata: {
      account_name: 'HSBC Premier Mastercard · Outstanding margin',
      period: 'As at Jun 8, 2026',
      account_count: 2,
    },
  }),
  // Cash flow averages
  dxFact({
    id: 'income',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly income, last 6 months',
    display_value: 'HK$380,000',
    numeric_value: 380_000,
    currency: 'HKD',
    tool_name: 'get_income_statement',
    calculation_method: 'mean',
    fact_scope: 'user_financial',
    display_order: 5,
    metadata: {
      period: 'Dec 2025 – May 2026',
      category: 'Income',
      transaction_count: 7,
      window: '6 months',
    },
  }),
  dxFact({
    id: 'spend',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly spending, last 6 months',
    display_value: 'HK$162,000',
    numeric_value: 162_000,
    currency: 'HKD',
    tool_name: 'get_burn_rate',
    calculation_method: 'mean',
    fact_scope: 'user_financial',
    display_order: 6,
    metadata: {
      period: 'Dec 2025 – May 2026',
      transaction_count: 893,
      window: '6 months',
    },
  }),
  // Trailing 3-month spend breakdown
  dxFact({
    id: 'exp_3m',
    source: 'quant',
    kind: 'metric',
    label: 'Total spending, trailing 3 months',
    display_value: 'HK$486,000',
    numeric_value: 486_000,
    currency: 'HKD',
    tool_name: 'get_expense_breakdown',
    calculation_method: 'Sum of all expense transactions',
    fact_scope: 'user_financial',
    display_order: 7,
    metadata: {
      period: 'Mar – May 2026',
      transaction_count: 418,
    },
  }),
  dxFact({
    id: 'travel_3m',
    source: 'quant',
    kind: 'metric',
    label: 'Travel spending, trailing 3 months',
    display_value: 'HK$185,000',
    numeric_value: 185_000,
    currency: 'HKD',
    tool_name: 'get_expense_breakdown',
    field_path: 'expense_breakdown.categories.0.amount',
    fact_scope: 'user_financial',
    display_order: 8,
    metadata: {
      period: 'Mar – May 2026',
      category: 'Travel',
      transaction_count: 34,
    },
  }),
  dxFact({
    id: 'housing_3m',
    source: 'quant',
    kind: 'metric',
    label: 'Housing spending, trailing 3 months',
    display_value: 'HK$120,000',
    numeric_value: 120_000,
    currency: 'HKD',
    tool_name: 'get_expense_breakdown',
    field_path: 'expense_breakdown.categories.1.amount',
    fact_scope: 'user_financial',
    display_order: 9,
    metadata: {
      period: 'Mar – May 2026',
      category: 'Housing / Rent',
      transaction_count: 3,
    },
  }),
  dxFact({
    id: 'dining_3m',
    source: 'quant',
    kind: 'metric',
    label: 'Food and dining, trailing 3 months',
    display_value: 'HK$68,000',
    numeric_value: 68_000,
    currency: 'HKD',
    tool_name: 'get_expense_breakdown',
    field_path: 'expense_breakdown.categories.2.amount',
    fact_scope: 'user_financial',
    display_order: 10,
    metadata: {
      period: 'Mar – May 2026',
      category: 'Food & Dining',
      transaction_count: 129,
    },
  }),
  dxFact({
    id: 'fitness_3m',
    source: 'quant',
    kind: 'metric',
    label: 'Health and fitness, trailing 3 months',
    display_value: 'HK$28,500',
    numeric_value: 28_500,
    currency: 'HKD',
    tool_name: 'get_expense_breakdown',
    field_path: 'expense_breakdown.categories.3.amount',
    fact_scope: 'user_financial',
    display_order: 11,
    metadata: {
      period: 'Mar – May 2026',
      category: 'Health & Fitness',
      transaction_count: 18,
    },
  }),
  // Month-to-date
  dxFact({
    id: 'june_mtd',
    source: 'quant',
    kind: 'metric',
    label: 'Spending so far this month (June)',
    display_value: 'HK$42,150',
    numeric_value: 42_150,
    currency: 'HKD',
    tool_name: 'get_budget_status',
    calculation_method: 'Running sum, month to date',
    fact_scope: 'user_financial',
    display_order: 12,
    metadata: {
      period: 'Jun 1 – Jun 8, 2026',
      transaction_count: 52,
    },
  }),
  // Market data (Scout)
  dxFact({
    id: 'deposit_rate',
    source: 'scout',
    kind: 'price',
    label: 'HK 12-month time-deposit benchmark rate',
    display_value: '3.45%',
    numeric_value: 3.45,
    unit: '%',
    tool_name: 'market_rate_search',
    url: 'https://www.hkma.gov.hk',
    fact_scope: 'external_market',
    display_order: 13,
    metadata: {
      match_query: 'HK 12-month time deposit benchmark rate Jun 2026',
      period: 'Jun 2026',
    },
  }),
  dxFact({
    id: 'buffer_norm',
    source: 'scout',
    kind: 'metric',
    label: 'Conventional emergency-fund standard',
    display_value: '3–6 months',
    tool_name: 'web_search',
    fact_scope: 'external_market',
    display_order: 14,
    metadata: {
      match_query: 'Emergency fund standard — conventional 3 to 6 months of expenses',
    },
  }),
  // Derived calculations
  dxFact({
    id: 'net_worth',
    source: 'calc',
    kind: 'derived',
    label: 'Net worth',
    display_value: 'HK$17,800,000',
    numeric_value: 17_800_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'total assets − total liabilities',
    fact_scope: 'derived',
    display_order: 15,
    metadata: {
      period: 'As at Jun 8, 2026',
    },
  }),
  dxFact({
    id: 'net_flow',
    source: 'calc',
    kind: 'cashflow',
    label: 'Average monthly net cash flow',
    display_value: 'HK$218,000',
    numeric_value: 218_000,
    currency: 'HKD',
    tool_name: 'get_income_statement',
    calculation_method: 'income − spending',
    fact_scope: 'derived',
    display_order: 16,
    metadata: {
      period: 'Dec 2025 – May 2026',
    },
  }),
  dxFact({
    id: 'savings_rate',
    source: 'calc',
    kind: 'ratio',
    label: 'Savings rate, last 6 months',
    display_value: '57.4%',
    numeric_value: 57.4,
    unit: '%',
    tool_name: 'get_savings_rate',
    calculation_method: 'net cash flow ÷ income',
    fact_scope: 'derived',
    display_order: 17,
    metadata: {
      period: 'Dec 2025 – May 2026',
    },
  }),
  dxFact({
    id: 'runway_zero',
    source: 'calc',
    kind: 'simulation',
    label: 'Zero-income runway from liquid assets',
    display_value: '36.3 months',
    numeric_value: 36.3,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'liquid assets ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 18,
    metadata: {
      account_name: 'HSBC Premier Savings',
    },
  }),
  dxFact({
    id: 'runway_net',
    source: 'calc',
    kind: 'simulation',
    label: 'Net-burn runway (salary intact)',
    display_value: 'Indefinite (Surplus)',
    numeric_value: null,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'liquid assets ÷ monthly deficit',
    fact_scope: 'derived',
    display_order: 19,
    metadata: {
      period: 'Dec 2025 – May 2026',
    },
  }),
]

const checkupClaim = (
  fact: FactRow,
  confidence: number,
  match: 'exact' | 'fuzzy'
): VerifiedClaim => ({
  fact_id: fact.id,
  label: fact.label,
  source: fact.source as 'quant' | 'calc' | 'scout',
  display_value: fact.display_value,
  numeric_value: fact.numeric_value ?? null,
  unit: fact.unit ?? null,
  match_type: match,
  confidence,
  tooltip: `Matches ${fact.tool_name ?? 'ledger'} output`,
})

export const DEMO_CHECKUP_VERIFICATIONS: VerifiedClaim[] = DEMO_CHECKUP_FACTS.map((fact) =>
  checkupClaim(fact, 1.0, 'exact')
)

/**
 * The answer body, authored as chat-native markdown. `{{FACT:id}}` tokens are
 * replaced inline by FactSpan citations; section headings are sentence-case
 * (never uppercase). Numbers live in the facts above, not in this prose.
 */
export const DEMO_CHECKUP_MARKDOWN = `# Financial diagnostic

This report integrates six months of ledger history with the current balance sheet, applying quantitative cash-flow analysis, burn-rate modelling, and reserve-adequacy assessment.

## Balance sheet

Total assets stand at {{FACT:total_assets}}, of which {{FACT:liquid}} is held in cash and demand deposits. Interest-bearing and market-linked holdings account for only {{FACT:invested}}, placing liquidity concentration at approximately 31.9% of the asset base. Against {{FACT:liabilities}} of outstanding card and consumer-credit obligations, net worth is {{FACT:net_worth}}. The balance sheet is solvent and liquid; the structural weakness is capital drag, not scale.

## Cash flow and savings rate

The trailing six-month average reveals a robust operating surplus.

| Metric | Monthly average | Assessment |
| --- | --- | --- |
| Income | {{FACT:income}} | High stability; diversified streams |
| Expenditure | {{FACT:spend}} | Well within safe limits |
| Net cash flow | {{FACT:net_flow}} | Strong surplus position |
| Savings rate | {{FACT:savings_rate}} | Excellent; well above prudent thresholds |

A high savings rate indicates that net worth is compounding rapidly. The surplus is substantial, allowing for systematic capital deployment. This minimizes reliance on a single income source and builds robust long-term wealth.

## Expenditure analysis — trailing three months

Total expenditure for the period was {{FACT:exp_3m}}. Travel represents a key discretionary line at {{FACT:travel_3m}}, equivalent to 38.1% of trailing spend, consistent with your Aman and Cathay business-class standards. Fixed housing costs of {{FACT:housing_3m}} are fully optimized. Food and dining at {{FACT:dining_3m}} and health and fitness at {{FACT:fitness_3m}} constitute the remaining primary lines. The remaining categories are individually modest.

Month-to-date expenditure in June stands at {{FACT:june_mtd}}. Discretionary draw remains fully aligned with monthly projections.

## Reserve adequacy and liquidity runway

Measured against current expenditure, liquid assets support an exceptional zero-income runway of {{FACT:runway_zero}} — far exceeding the {{FACT:buffer_norm}} conventional reserve standard. This cash surplus represents a significant opportunity cost. With salary and dividend income maintained, the monthly surplus is added directly to your liquid reserves, indicating a highly liquid position but highlighting substantial capital drag.

## Strategic recommendations

1. **Capital redeployment of idle cash.** The zero-income runway of {{FACT:runway_zero}} is excessive. A three-to-six month reserve of {{FACT:buffer_norm}} is sufficient, meaning a substantial portion of your {{FACT:liquid}} cash can be safely redeployed.
2. **Systematic investment allocation.** Transferring excess liquid cash into interest-bearing instruments or index portfolios prevents cash drag. HK time deposits yield {{FACT:deposit_rate}} risk-free, while global broad-market ETFs target higher long-term nominal returns.
3. **Pre-commitment savings structure.** Maintain a disciplined savings structure of at least 40% of income to ensure Q2 dividend pools and luxury travel outlays are fully funded from cash flows rather than trimming equity.
4. **Operating review cadence.** A brief weekly reconciliation of positions against the monthly budget ensures high-end discretionary spending remains optimized without any structural drag.`

export const SPOTLIGHT_ANSWER_PARTS: AnalysisPart[] = [
  { type: 'text', text: DEMO_CHECKUP_MARKDOWN },
]

export const SPOTLIGHT_ANSWER_TYPOGRAPHY = [
  '[&>div]:!text-[13px] [&>div]:!leading-[1.55]',
  '[&_p]:!text-[13px] [&_p]:!leading-[1.55] [&_p]:!mb-2.5 [&_p]:!text-zinc-300',
  '[&_li]:!text-[13px] [&_li]:!leading-[1.55] [&_li]:!text-zinc-300',
  '[&_ul]:!my-2.5 [&_ol]:!my-2.5 [&_ul]:!space-y-1.5 [&_ol]:!space-y-1.5',
  '[&_h1]:!text-[18px] [&_h1]:!mb-3 [&_h1]:!text-white',
  '[&_h2]:!text-[14px] [&_h2]:!mt-5 [&_h2]:!mb-2 [&_h2]:!text-zinc-100',
  '[&_h3]:!text-[13px] [&_h3]:!mt-4 [&_h3]:!mb-2 [&_h3]:!text-zinc-200',
  '[&_strong]:!text-white',
  '[&_table]:!my-3 [&_td]:!py-1.5 [&_td]:!text-[12.5px] [&_td]:!text-zinc-300 [&_th]:!py-1.5 [&_th]:!text-zinc-400',
  '[&_thead]:!border-white/10 [&_tr]:!border-white/10',
  '[&_button]:!text-zinc-200',
].join(' ')

export const SPOTLIGHT_STATIC_CARDS = [
  {
    factId: 'liquid',
    className: 'left-[-210px] top-[48px] scale-100',
  },
  {
    factId: 'invested',
    className: 'right-[-178px] top-[156px] scale-100',
  },
  {
    factId: 'fitness_3m',
    className: 'left-[96px] top-[486px] scale-100',
  },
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
