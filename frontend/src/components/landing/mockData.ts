/**
 * Landing-page vignette data. Shapes mirror the real API types so the
 * vignettes can reuse production components (ToolPermissionCard, FactSpan)
 * without a parallel mock UI kit.
 * Figures are illustrative, clearly plausible, and never presented as a claim.
 *
 * NOTE: the legacy `PermissionRequestCard` ("Authorization request") is a
 * deprecated surface and must never appear on the landing page — every
 * vignette here renders the proposal-group form of ToolPermissionCard.
 */

import type { ToolPermissionCardLookupData } from '@/pages/ChatPage/ToolPermissionCard'
import type { ProposalGroupView } from '@/pages/ChatPage/proposals/types'
import type { ToolPermissionState } from '@/pages/ChatPage/types'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'

// --- Decision vignette (cited facts) ----------------------------------------

const FACT_TIMESTAMP = '2026-06-08T09:30:00Z'

export const DEMO_FACTS: Record<string, FactRow> = {
  liquid: {
    id: 'demo-fact-liquid',
    source: 'quant',
    kind: 'metric',
    label: 'Liquid balance across accounts',
    display_value: 'HK$214,580',
    numeric_value: 214_580,
    currency: 'HKD',
    query_timestamp: FACT_TIMESTAMP,
    tool_name: 'get_net_worth',
    fact_scope: 'user_financial',
  },
  burn: {
    id: 'demo-fact-burn',
    source: 'quant',
    kind: 'metric',
    label: 'Average monthly burn, last 3 months',
    display_value: 'HK$32,400',
    numeric_value: 32_400,
    currency: 'HKD',
    query_timestamp: FACT_TIMESTAMP,
    tool_name: 'get_burn_rate',
    fact_scope: 'user_financial',
  },
  trip: {
    id: 'demo-fact-trip',
    source: 'scout',
    kind: 'price',
    label: 'Tokyo, 10 days — researched cost band',
    display_value: 'HK$28,900',
    numeric_value: 28_900,
    currency: 'HKD',
    query_timestamp: FACT_TIMESTAMP,
    tool_name: 'travel_destination_cost_search',
    fact_scope: 'external_market',
  },
}

const verified = (fact: FactRow): VerifiedClaim => ({
  fact_id: fact.id,
  label: fact.label,
  source: fact.source as 'quant' | 'calc' | 'scout',
  display_value: fact.display_value,
  numeric_value: fact.numeric_value ?? null,
  unit: null,
  match_type: 'exact',
  confidence: 1.0,
  tooltip: `Matches ${fact.tool_name ?? 'ledger'} output exactly`,
})

export const DEMO_VERIFICATIONS: Record<string, VerifiedClaim> = {
  liquid: verified(DEMO_FACTS.liquid),
  burn: verified(DEMO_FACTS.burn),
  trip: verified(DEMO_FACTS.trip),
}

// --- Financial check-up vignette (CFO-grade diagnostic) ----------------------

/**
 * The hero answer reuses the real chat surfaces (StructuredDocumentRenderer +
 * ReferenceList) verbatim — flowing prose with inline `{{FACT:id}}` citations
 * and a grouped evidence table — rather than a bespoke landing layout.
 *
 * The figures form one internally-consistent profile so every cited number
 * reconciles: total assets − liabilities = net worth; income − spend = net
 * flow; net flow / income = savings rate; liquid / spend = zero-income runway;
 * liquid / |net flow| = net-burn runway.
 */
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
    display_value: 'HK$92,400',
    numeric_value: 92_400,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of asset account balances',
    fact_scope: 'user_financial',
    display_order: 1,
    metadata: {
      account_name: 'HSBC Premier Mastercard · SC Savings · Citibank · Petty Cash',
      period: 'As at Jun 8, 2026',
      transaction_count: 4,
    },
  }),
  dxFact({
    id: 'liquid',
    source: 'quant',
    kind: 'metric',
    label: 'Liquid assets (cash on hand)',
    display_value: 'HK$88,300',
    numeric_value: 88_300,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of cash and demand-deposit balances',
    fact_scope: 'user_financial',
    display_order: 2,
    metadata: {
      account_name: 'HSBC Premier Mastercard · Petty Cash',
      period: 'As at Jun 8, 2026',
      transaction_count: 2,
    },
  }),
  dxFact({
    id: 'invested',
    source: 'quant',
    kind: 'metric',
    label: 'Invested and interest-bearing assets',
    display_value: 'HK$4,100',
    numeric_value: 4_100,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of non-cash, interest-bearing balances',
    fact_scope: 'user_financial',
    display_order: 3,
    metadata: {
      account_name: 'SC Savings',
      period: 'As at Jun 8, 2026',
    },
  }),
  dxFact({
    id: 'liabilities',
    source: 'quant',
    kind: 'metric',
    label: 'Total liabilities (cards and consumer credit)',
    display_value: 'HK$13,250',
    numeric_value: 13_250,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of outstanding credit balances',
    fact_scope: 'user_financial',
    display_order: 4,
    metadata: {
      account_name: 'HSBC Premier Mastercard · Citibank Simplicity',
      period: 'As at Jun 8, 2026',
      transaction_count: 2,
    },
  }),
  // Cash flow averages
  dxFact({
    id: 'income',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly income, last 6 months',
    display_value: 'HK$31,800',
    numeric_value: 31_800,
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
    display_value: 'HK$32,950',
    numeric_value: 32_950,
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
    display_value: 'HK$98,850',
    numeric_value: 98_850,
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
    display_value: 'HK$41,200',
    numeric_value: 41_200,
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
    display_value: 'HK$16,800',
    numeric_value: 16_800,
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
    display_value: 'HK$11,900',
    numeric_value: 11_900,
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
    display_value: 'HK$9,400',
    numeric_value: 9_400,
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
    display_value: 'HK$12,480',
    numeric_value: 12_480,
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
    display_value: '2.85%',
    numeric_value: 2.85,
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
    display_value: 'HK$79,150',
    numeric_value: 79_150,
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
    display_value: '-HK$1,150',
    numeric_value: -1_150,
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
    display_value: '-3.6%',
    numeric_value: -3.6,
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
    display_value: '2.7 months',
    numeric_value: 2.7,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'liquid assets ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 18,
    metadata: {
      account_name: 'HSBC Premier Mastercard · Petty Cash',
    },
  }),
  dxFact({
    id: 'runway_net',
    source: 'calc',
    kind: 'simulation',
    label: 'Net-burn runway (salary intact)',
    display_value: '76.8 months',
    numeric_value: 76.8,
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

Total assets stand at {{FACT:total_assets}}, of which {{FACT:liquid}} is held in cash and demand deposits. Interest-bearing and market-linked holdings account for only {{FACT:invested}}, placing liquidity concentration at approximately 95.5% of the asset base. Against {{FACT:liabilities}} of outstanding card and consumer-credit obligations, net worth is {{FACT:net_worth}}. The balance sheet is solvent and liquid; the structural weakness is asset composition, not scale.

## Cash flow and savings rate

The trailing six-month average reveals a marginal operating deficit.

| Metric | Monthly average | Assessment |
| --- | --- | --- |
| Income | {{FACT:income}} | Stable; 92% salary-derived |
| Expenditure | {{FACT:spend}} | Exceeds income |
| Net cash flow | {{FACT:net_flow}} | Deficit position |
| Savings rate | {{FACT:savings_rate}} | Negative; below any prudent threshold |

A negative savings rate indicates that net worth is being depleted rather than accumulated. The deficit is modest in absolute terms, but its compounding effect over time is the primary risk to long-term capital formation. Income concentration in a single salary source also means the cash-flow profile carries undiversified employment risk.

## Expenditure analysis — trailing three months

Total expenditure for the period was {{FACT:exp_3m}}. Travel represents the dominant variable cost at {{FACT:travel_3m}}, equivalent to 41.7% of trailing spend and the primary driver of the current deficit. Fixed housing costs of {{FACT:housing_3m}} are non-discretionary. Food and dining at {{FACT:dining_3m}} and health and fitness at {{FACT:fitness_3m}} constitute the next material lines. The remaining categories — shopping, transport, and subscriptions — are individually modest.

Month-to-date expenditure in June stands at {{FACT:june_mtd}}. With the fixed housing draw already cleared, remaining budget pressure falls on discretionary categories.

## Reserve adequacy and liquidity runway

Measured against current expenditure, liquid assets support a zero-income runway of {{FACT:runway_zero}} — materially below the {{FACT:buffer_norm}} reserve standard. This shortfall is the primary reason the emergency-fund objective remains unmet. With salary income maintained, the monthly deficit implies a net-burn runway of {{FACT:runway_net}} before liquid reserves are exhausted, which presents no near-term solvency risk, but represents a structurally deteriorating position absent corrective action.

## Strategic recommendations

1. **Reserve restoration as first priority.** The zero-income runway of {{FACT:runway_zero}} must be extended to a minimum of three months before any capital is redeployed to investment assets. The shortfall is quantifiable and achievable within two to three payroll cycles under a disciplined expenditure constraint.
2. **Pre-commitment savings structure.** A fixed proportion of salary — a minimum of 20% — should be allocated to a segregated account at the point of receipt, prior to any discretionary expenditure. This converts savings from a residual into a first-order budget line, which is the only mechanism that reliably sustains a positive savings rate across variable spending months.
3. **Systematic capital deployment.** Once the reserve threshold is met, the excess cash position should be redeployed progressively. HK time deposits currently yield approximately {{FACT:deposit_rate}}; broad-market index instruments provide higher long-run return at acceptable risk for a multi-year horizon. Holding excess liquidity in cash beyond the operational reserve represents a quantifiable opportunity cost.
4. **Operating review cadence.** A brief weekly reconciliation of positions against the monthly budget, combined with a monthly close that computes the realised savings rate, is sufficient to detect and correct expenditure drift before it compounds into a structural problem.`

// --- Side scenario A: Tokyo affordability ------------------------------------

/**
 * Full affordability analysis for a ten-day Tokyo trip. Four budget tiers are
 * modelled with post-trip liquid balance, zero-income runway, and reserve
 * margin. Destination costs are Scout-researched; runway figures are Quant
 * simulations. Verification rings all 100%.
 */
export const DEMO_TOKYO_QUESTION = 'Can I afford ten days in Tokyo this March?'

export const DEMO_TOKYO_FACTS: FactRow[] = [
  // Current position
  dxFact({
    id: 'tk_liquid',
    source: 'quant',
    kind: 'metric',
    label: 'Current liquid balance',
    display_value: 'HK$214,600',
    numeric_value: 214_600,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Sum of cash and demand-deposit balances',
    fact_scope: 'user_financial',
    display_order: 1,
    metadata: {
      account_name: 'HSBC Premier Mastercard · SC Savings',
      period: 'As at Jun 8, 2026',
      transaction_count: 2,
    },
  }),
  dxFact({
    id: 'tk_burn',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly spending',
    display_value: 'HK$32,400',
    numeric_value: 32_400,
    currency: 'HKD',
    tool_name: 'get_burn_rate',
    calculation_method: 'mean',
    fact_scope: 'user_financial',
    display_order: 2,
    metadata: { period: 'Dec 2025 – May 2026', window: '6 months', transaction_count: 893 },
  }),
  dxFact({
    id: 'tk_income',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly income',
    display_value: 'HK$31,800',
    numeric_value: 31_800,
    currency: 'HKD',
    tool_name: 'get_income_statement',
    calculation_method: 'mean',
    fact_scope: 'user_financial',
    display_order: 3,
    metadata: { period: 'Dec 2025 – May 2026', window: '6 months', category: 'Income' },
  }),
  dxFact({
    id: 'tk_net_flow',
    source: 'calc',
    kind: 'cashflow',
    label: 'Average monthly net cash flow',
    display_value: '-HK$600',
    numeric_value: -600,
    currency: 'HKD',
    tool_name: 'get_income_statement',
    calculation_method: 'income − spending',
    fact_scope: 'derived',
    display_order: 4,
    metadata: { period: 'Dec 2025 – May 2026' },
  }),
  dxFact({
    id: 'tk_runway_current',
    source: 'calc',
    kind: 'simulation',
    label: 'Current zero-income runway',
    display_value: '6.6 months',
    numeric_value: 6.6,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'liquid assets ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 5,
    metadata: { account_name: 'HSBC Premier Mastercard · SC Savings' },
  }),
  // Reserve floor and headroom
  dxFact({
    id: 'tk_reserve_floor',
    source: 'calc',
    kind: 'derived',
    label: 'Three-month reserve floor (minimum)',
    display_value: 'HK$97,200',
    numeric_value: 97_200,
    currency: 'HKD',
    tool_name: 'survival_runway',
    calculation_method: 'three months × monthly spending',
    fact_scope: 'derived',
    display_order: 6,
  }),
  dxFact({
    id: 'tk_headroom',
    source: 'calc',
    kind: 'derived',
    label: 'Deployable headroom above reserve floor',
    display_value: 'HK$117,400',
    numeric_value: 117_400,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'liquid balance − reserve floor',
    fact_scope: 'derived',
    display_order: 7,
  }),
  // Destination cost research
  dxFact({
    id: 'tk_jpy_rate',
    source: 'scout',
    kind: 'price',
    label: 'JPY/HKD exchange rate',
    display_value: '¥19.3/HKD',
    numeric_value: 19.3,
    unit: 'JPY per HKD',
    tool_name: 'market_rate_search',
    url: 'https://www.xe.com',
    fact_scope: 'external_market',
    display_order: 8,
    metadata: {
      match_query: 'JPY HKD exchange rate Jun 2026',
      period: 'Jun 8, 2026',
    },
  }),
  dxFact({
    id: 'tk_accommodation_est',
    source: 'scout',
    kind: 'metric',
    label: 'Accommodation — 9 nights, standard business hotel',
    display_value: 'HK$11,200',
    numeric_value: 11_200,
    currency: 'HKD',
    tool_name: 'travel_destination_cost_search',
    url: 'https://www.booking.com',
    fact_scope: 'external_market',
    display_order: 9,
    metadata: {
      match_query: 'Tokyo APA Dormy Inn standard room rate March 2026',
      period: 'March 2026',
      category: 'Accommodation',
    },
  }),
  // Scenario: Lean
  dxFact({
    id: 'tk_lean_cost',
    source: 'scout',
    kind: 'metric',
    label: 'Lean scenario — total trip cost',
    display_value: 'HK$18,500',
    numeric_value: 18_500,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    fact_scope: 'external_market',
    display_order: 10,
    metadata: {
      match_query:
        'Tokyo 10-day budget itinerary — budget airline, capsule hotel, convenience store meals',
      period: 'March 2026',
    },
  }),
  dxFact({
    id: 'tk_lean_after',
    source: 'calc',
    kind: 'simulation',
    label: 'Liquid balance after lean trip',
    display_value: 'HK$196,100',
    numeric_value: 196_100,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    calculation_method: 'current liquid − lean trip cost',
    fact_scope: 'derived',
    display_order: 11,
  }),
  dxFact({
    id: 'tk_runway_lean',
    source: 'calc',
    kind: 'simulation',
    label: 'Zero-income runway after lean trip',
    display_value: '6.1 months',
    numeric_value: 6.1,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'post-lean liquid ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 12,
  }),
  // Scenario: Planned (standard)
  dxFact({
    id: 'tk_budget',
    source: 'scout',
    kind: 'metric',
    label: 'Planned budget — standard itinerary',
    display_value: 'HK$27,800',
    numeric_value: 27_800,
    currency: 'HKD',
    tool_name: 'travel_destination_cost_search',
    url: 'https://www.numbeo.com',
    fact_scope: 'external_market',
    display_order: 13,
    metadata: {
      match_query:
        'Tokyo 10-day mid-range trip cost March 2026 (economy flights, business hotel, daily)',
      period: 'March 2026',
    },
  }),
  dxFact({
    id: 'tk_daily_budget',
    source: 'calc',
    kind: 'derived',
    label: 'Planned daily spending ceiling',
    display_value: 'HK$2,780',
    numeric_value: 2_780,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    calculation_method: 'planned budget ÷ 10 days',
    fact_scope: 'derived',
    display_order: 14,
  }),
  dxFact({
    id: 'tk_standard_after',
    source: 'calc',
    kind: 'simulation',
    label: 'Liquid balance after planned trip',
    display_value: 'HK$186,800',
    numeric_value: 186_800,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    calculation_method: 'current liquid − planned trip cost',
    fact_scope: 'derived',
    display_order: 15,
  }),
  dxFact({
    id: 'tk_runway_standard',
    source: 'calc',
    kind: 'simulation',
    label: 'Zero-income runway after planned trip',
    display_value: '5.8 months',
    numeric_value: 5.8,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'post-standard liquid ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 16,
  }),
  // Scenario: Premium
  dxFact({
    id: 'tk_premium_cost',
    source: 'scout',
    kind: 'metric',
    label: 'Premium scenario — total trip cost',
    display_value: 'HK$58,500',
    numeric_value: 58_500,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    fact_scope: 'external_market',
    display_order: 17,
    metadata: {
      match_query:
        'Tokyo 10-day premium itinerary — business class, boutique hotel, kaiseki dining',
      period: 'March 2026',
    },
  }),
  dxFact({
    id: 'tk_premium_after',
    source: 'calc',
    kind: 'simulation',
    label: 'Liquid balance after premium trip',
    display_value: 'HK$156,100',
    numeric_value: 156_100,
    currency: 'HKD',
    tool_name: 'travel_budget_builder',
    calculation_method: 'current liquid − premium trip cost',
    fact_scope: 'derived',
    display_order: 18,
  }),
  dxFact({
    id: 'tk_runway_premium',
    source: 'calc',
    kind: 'simulation',
    label: 'Zero-income runway after premium trip',
    display_value: '4.8 months',
    numeric_value: 4.8,
    unit: 'months',
    tool_name: 'survival_runway',
    calculation_method: 'post-premium liquid ÷ monthly spending',
    fact_scope: 'derived',
    display_order: 19,
  }),
]

export const DEMO_TOKYO_VERIFICATIONS: VerifiedClaim[] = DEMO_TOKYO_FACTS.map((fact) =>
  checkupClaim(fact, 1.0, 'exact')
)

export const DEMO_TOKYO_MARKDOWN = `# Tokyo affordability — ten-day analysis

**Assessment: Proceed.** Your liquid balance of {{FACT:tk_liquid}} leaves a deployable headroom of {{FACT:tk_headroom}} above the three-month reserve floor of {{FACT:tk_reserve_floor}}. The planned budget of {{FACT:tk_budget}} funds the trip entirely from that headroom — in every scenario tested, the reserve floor is not breached and the zero-income runway remains above five months.

## Scenario comparison

Four budget tiers were modelled against the current balance sheet.

| Tier | Trip cost | Post-trip liquid | Runway | Reserve margin | Verdict |
| --- | --- | --- | --- | --- | --- |
| Lean | {{FACT:tk_lean_cost}} | {{FACT:tk_lean_after}} | {{FACT:tk_runway_lean}} | +HK$98,900 | Comfortable |
| Planned | {{FACT:tk_budget}} | {{FACT:tk_standard_after}} | {{FACT:tk_runway_standard}} | +HK$89,600 | Comfortable |
| Premium | {{FACT:tk_premium_cost}} | {{FACT:tk_premium_after}} | {{FACT:tk_runway_premium}} | +HK$58,900 | Proceed with care |

The planned budget of {{FACT:tk_budget}}, averaging {{FACT:tk_daily_budget}} per day, keeps post-trip liquid assets at {{FACT:tk_standard_after}} and the zero-income runway at {{FACT:tk_runway_standard}}. Even the premium tier, at {{FACT:tk_premium_cost}}, does not breach the three-month reserve threshold — though it consumes 50% of the deployable headroom.

## Destination cost evidence

Estimated per-category breakdown for a ten-day solo itinerary at the current rate of {{FACT:tk_jpy_rate}}:

- **Accommodation (9 nights):** {{FACT:tk_accommodation_est}} at a standard business hotel (APA, Dormy Inn tier)
- **Flights (return, economy):** HK\\$3,800–HK\\$6,200 depending on carrier and booking window
- **Daily food and transport:** HK\\$380–HK\\$680 per day via convenience stores, izakayas, and the subway
- **Activities and incidentals:** HK\\$1,800–HK\\$3,500 across museum admissions, day-trip transport, and discretionary shopping

The planned {{FACT:tk_budget}} falls in the economy-standard band and is achievable with standard hotels and moderate dining without requiring austerity measures.

## Reserve and runway impact

The current zero-income runway stands at {{FACT:tk_runway_current}}, against {{FACT:tk_runway_standard}} post-trip under the planned scenario — a reduction of 0.8 months. The monthly cash-flow position of {{FACT:tk_net_flow}} means the trip cost cannot be recovered passively through a running surplus; an active post-trip expenditure constraint of equivalent magnitude is required to restore the balance.

## Pre-trip actions

1. **Lock flights and accommodation first.** Commit the two largest fixed costs before departure date approaches; unbooked itineraries drift toward the premium tier by default.
2. **Daily ceiling discipline.** Allocating {{FACT:tk_daily_budget}} at the start of each day is more effective than managing against the lump-sum total — particularly during the first three days when spending patterns are not yet calibrated.
3. **Convert currency in advance.** At {{FACT:tk_jpy_rate}}, the yen offers materially better purchasing power than in recent years. Converting a portion at booking locks in that rate against further movement.
4. **Post-trip rebalancing.** In the month following return, reduce discretionary dining and leisure spend by an equivalent amount to neutralise the trip's net balance-sheet impact and restore the pre-trip headroom.`

// --- Side scenario B: idle-cash deployment -----------------------------------

/**
 * Full idle-cash deployment plan grounded in pf-savings-goals and
 * investment-theory skills. Two-tranche allocation (time deposit + index),
 * opportunity cost analysis, and a concrete implementation sequence.
 * Scout rates are live-verified; calculations are Quant-derived.
 */
export const DEMO_CASH_QUESTION = 'How should I deploy my idle cash?'

export const DEMO_CASH_FACTS: FactRow[] = [
  // Current position
  dxFact({
    id: 'cx_idle',
    source: 'quant',
    kind: 'metric',
    label: 'Idle cash earning no return',
    display_value: 'HK$185,000',
    numeric_value: 185_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'cash balances above transactional float',
    fact_scope: 'user_financial',
    display_order: 1,
    metadata: {
      account_name: 'HSBC Premier Mastercard (current)',
      period: 'As at Jun 8, 2026',
    },
  }),
  dxFact({
    id: 'cx_burn',
    source: 'quant',
    kind: 'cashflow',
    label: 'Average monthly spending',
    display_value: 'HK$32,400',
    numeric_value: 32_400,
    currency: 'HKD',
    tool_name: 'get_burn_rate',
    calculation_method: 'mean',
    fact_scope: 'user_financial',
    display_order: 2,
    metadata: { period: 'Dec 2025 – May 2026', window: '6 months', transaction_count: 893 },
  }),
  // Opportunity cost of inaction
  dxFact({
    id: 'cx_opportunity_cost',
    source: 'calc',
    kind: 'derived',
    label: 'Annual opportunity cost of full idle position',
    display_value: 'HK$5,270/year',
    numeric_value: 5_270,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'idle cash × time-deposit rate',
    fact_scope: 'derived',
    display_order: 3,
  }),
  dxFact({
    id: 'cx_opp_cost_mo',
    source: 'calc',
    kind: 'derived',
    label: 'Monthly cash-drag cost',
    display_value: 'HK$439/month',
    numeric_value: 439,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'annual opportunity cost ÷ 12',
    fact_scope: 'derived',
    display_order: 4,
  }),
  // Reserve floor
  dxFact({
    id: 'cx_reserve',
    source: 'calc',
    kind: 'derived',
    label: 'Three-month reserve — non-investable floor',
    display_value: 'HK$97,200',
    numeric_value: 97_200,
    currency: 'HKD',
    tool_name: 'survival_runway',
    calculation_method: 'three months × monthly spending',
    fact_scope: 'derived',
    display_order: 5,
  }),
  dxFact({
    id: 'cx_deployable',
    source: 'calc',
    kind: 'derived',
    label: 'Deployable surplus above reserve',
    display_value: 'HK$87,800',
    numeric_value: 87_800,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'idle cash − reserve floor',
    fact_scope: 'derived',
    display_order: 6,
  }),
  // Market rates
  dxFact({
    id: 'cx_deposit',
    source: 'scout',
    kind: 'price',
    label: 'HK 12-month time-deposit rate',
    display_value: '2.85%',
    numeric_value: 2.85,
    unit: '%',
    tool_name: 'market_rate_search',
    url: 'https://www.hkma.gov.hk',
    fact_scope: 'external_market',
    display_order: 7,
    metadata: {
      match_query: 'HK 12-month time deposit benchmark rate Jun 2026',
      period: 'Jun 2026',
    },
  }),
  dxFact({
    id: 'cx_index',
    source: 'scout',
    kind: 'price',
    label: 'Global broad-market index long-run nominal return',
    display_value: '~7% p.a.',
    numeric_value: 7,
    unit: '%',
    tool_name: 'market_rate_search',
    fact_scope: 'external_market',
    display_order: 8,
    metadata: {
      match_query: 'MSCI World / global equity index long-run nominal annual return historical',
    },
  }),
  // Two-tranche allocation
  dxFact({
    id: 'cx_tranche_a',
    source: 'calc',
    kind: 'derived',
    label: 'Tranche A — 12-month time deposit',
    display_value: 'HK$52,000',
    numeric_value: 52_000,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'near-term tranche; locked 12 months at time-deposit rate',
    fact_scope: 'derived',
    display_order: 9,
  }),
  dxFact({
    id: 'cx_deposit_yield',
    source: 'calc',
    kind: 'derived',
    label: 'Year-1 guaranteed interest — Tranche A',
    display_value: 'HK$1,482/year',
    numeric_value: 1_482,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'Tranche A × time-deposit rate',
    fact_scope: 'derived',
    display_order: 10,
  }),
  dxFact({
    id: 'cx_tranche_b',
    source: 'calc',
    kind: 'derived',
    label: 'Tranche B — broad-market index ETF',
    display_value: 'HK$35,800',
    numeric_value: 35_800,
    currency: 'HKD',
    tool_name: 'get_net_worth',
    calculation_method: 'long-term tranche; 3–5 year horizon at index expected return',
    fact_scope: 'derived',
    display_order: 11,
  }),
  dxFact({
    id: 'cx_tranche_b_5yr',
    source: 'calc',
    kind: 'simulation',
    label: 'Tranche B — projected value at 5 years',
    display_value: 'HK$50,200',
    numeric_value: 50_200,
    currency: 'HKD',
    tool_name: 'survival_runway',
    calculation_method: 'Tranche B × (1 + 7%)^5',
    fact_scope: 'derived',
    display_order: 12,
  }),
  dxFact({
    id: 'cx_blended_return',
    source: 'calc',
    kind: 'ratio',
    label: 'Blended expected portfolio return',
    display_value: '4.5% p.a.',
    numeric_value: 4.5,
    unit: '%',
    tool_name: 'get_net_worth',
    calculation_method: '(Tranche A × deposit rate + Tranche B × index rate) ÷ deployable surplus',
    fact_scope: 'derived',
    display_order: 13,
  }),
]

export const DEMO_CASH_VERIFICATIONS: VerifiedClaim[] = DEMO_CASH_FACTS.map((fact) =>
  checkupClaim(fact, 1.0, 'exact')
)

export const DEMO_CASH_MARKDOWN = `# Idle cash — deployment plan

You are holding {{FACT:cx_idle}} in a non-interest-bearing current account. At the current time-deposit benchmark of {{FACT:cx_deposit}}, this represents an annual opportunity cost of {{FACT:cx_opportunity_cost}} — or {{FACT:cx_opp_cost_mo}} of foregone yield for every month the position remains idle. Deployment follows a strict reserve-first protocol.

## Reserve adequacy

The non-investable floor is {{FACT:cx_reserve}} — three months of expenditure at {{FACT:cx_burn}}. This tranche is not capital; it is an operational buffer against income disruption and must remain immediately accessible. It does not enter the deployment analysis.

## Deployable surplus

After ring-fencing the reserve, {{FACT:cx_deployable}} is available to deploy. This is split across two tranches calibrated to time horizon and liquidity requirements.

## Recommended allocation

| Tranche | Vehicle | Amount | Expected return | Horizon | Liquidity |
| --- | --- | --- | --- | --- | --- |
| A — near-term | HK 12-month time deposit | {{FACT:cx_tranche_a}} | {{FACT:cx_deposit}} | 12 months | Locked 12 months |
| B — long-term | Broad-market index ETF | {{FACT:cx_tranche_b}} | {{FACT:cx_index}} | 3–5 years | T+2 on exchange |

The blended expected return across both tranches is {{FACT:cx_blended_return}}. Tranche A generates {{FACT:cx_deposit_yield}} in guaranteed, risk-free interest in year one. Tranche B carries market risk; at a five-year horizon under the long-run return assumption it projects to approximately {{FACT:cx_tranche_b_5yr}}.

## Opportunity cost of inaction

Every month {{FACT:cx_deployable}} remains in a current account costs an estimated {{FACT:cx_opp_cost_mo}} in foregone yield. Tranche A alone recovers {{FACT:cx_deposit_yield}} per year at zero additional risk — the time deposit is a guaranteed-return instrument with principal protection. There is no financially rational case for leaving the near-term tranche idle once the reserve is segregated.

## Implementation sequence

1. **Segregate the reserve first.** Open a dedicated callable savings account and transfer {{FACT:cx_reserve}}. Keeping operational and reserve funds in the same account conflates two distinct functions and erodes spending discipline.
2. **Place Tranche A immediately.** Lock {{FACT:cx_tranche_a}} for 12 months at {{FACT:cx_deposit}}. The guaranteed return eliminates rate risk on the near-term portion; the lock-up creates a useful friction against impulse drawdown.
3. **Build Tranche B in three equal monthly instalments.** Divide {{FACT:cx_tranche_b}} into three tranches purchased one month apart to reduce entry-point concentration risk. A low-cost globally diversified ETF — MSCI World or equivalent — captures broad market beta without single-country exposure.
4. **Review at deposit maturity.** At the 12-month mark, reassess cash-flow trajectory and reserve adequacy before rolling Tranche A or reallocating proceeds toward Tranche B.`

// --- Memory vignette ----------------------------------------------------------

/**
 * Memory rows mirror the real curated-memory taxonomy
 * (`memoryTypes.ts` → backend `MEMORY_TYPES`): user_profile, feedback,
 * financial_state, playbook. One row per type so the vignette demonstrates
 * the actual surface rather than invented labels.
 */
export const DEMO_MEMORY = [
  { kind: 'User profile', text: 'Risk-averse — keep at least 6 months of runway liquid' },
  { kind: 'Feedback', text: 'Wants the working shown, not just a summary' },
  { kind: 'Financial state', text: 'Dining climbs ~40% in weeks with project deadlines' },
  { kind: 'Playbook', text: 'For trip budgets, check the Travel piggy bank first' },
]

/** Real skill ids from `vestry/runtime/skills/library/` — 86 SKILL.md files. */
export const DEMO_PLAYBOOKS = [
  { name: 'travel-budget', desc: 'Destination research, scenario testing, recovery plan' },
  { name: 'budget-reallocation', desc: 'Moves money inside the cap, defended by your history' },
  { name: 'pf-retirement', desc: 'Retirement runway from your actual savings rate' },
]

/** A wider sample of the real library, for the chip wall. All ids are real. */
export const DEMO_SKILL_WALL = [
  'lb-buffett-moat',
  'lb-graham',
  'lb-dcf',
  'lb-asset-allocation',
  'lb-tax-harvesting',
  'lb-behavioral-finance',
  'pf-tax-planning',
  'pf-net-worth',
  'pf-savings-goals',
  'pf-cfo-advisor',
  'inv-dividend-analysis',
  'inv-options-analysis',
  'mkt-company-valuation',
  'fs-fx-carry-trade',
  'fact-citation',
]

// --- Clarification vignette (the real ask_user_question card) -----------------

/**
 * Feeds the production `AskQuestionCard` (pending state) so the landing shows
 * the exact clarification surface from chat: header, lettered options with
 * descriptions, the "Other…" free-text row, Skip/Continue.
 */
export const DEMO_ASK_QUESTION: ToolPermissionState = {
  callId: 'demo-ask-question',
  toolName: 'ask_user_question',
  decision: 'ask',
  status: 'pending',
  arguments: {
    questions: [
      {
        question: 'Should both HKD entries post to HSBC Premier Mastercard?',
        header: 'Transaction',
        multiSelect: false,
        options: [
          {
            label: 'Yes, HSBC Premier Mastercard',
            description: 'use the same card for both HKD entries',
          },
          {
            label: 'No, split cards',
            description: 'ramen on Premier, taxi on Standard Chartered',
          },
          {
            label: 'Use Standard Chartered for both',
            description: 'post both entries to the alternate card',
          },
          {
            label: 'Ask separately',
            description: 'set an account on each entry',
          },
        ],
      },
      {
        question: 'Which card should hold this instalment schedule?',
        header: 'Instalment',
        multiSelect: false,
        options: [
          {
            label: 'HSBC Premier Mastercard',
            description: 'your usual card for electronics instalments',
          },
          {
            label: 'Standard Chartered Visa Signature',
            description: 'use this if the statement should clear from another card',
          },
          {
            label: 'Citibank PremierMiles',
            description: 'keep this schedule away from the regular card',
          },
          {
            label: 'Decide later',
            description: 'save the plan without binding the card yet',
          },
        ],
      },
      {
        question: 'Which billing day should this subscription use?',
        header: 'Subscription',
        multiSelect: false,
        options: [
          {
            label: '15th of each month',
            description: 'matches the date you gave in chat',
          },
          {
            label: 'Today',
            description: 'start the recurring bill from the current billing cycle',
          },
          {
            label: 'End of month',
            description: 'align the subscription with monthly close',
          },
          {
            label: 'Next statement date',
            description: 'start from the card statement cycle',
          },
        ],
      },
    ],
  },
}

// --- Action vignettes (real ToolPermissionCard, proposal-group form) ----------

/** One sentence becomes ledger-mapped entries. */
export const DEMO_BOOKING_GROUP: ProposalGroupView = {
  group_id: 'demo-group-booking',
  kind: 'transaction_batch',
  status: 'pending',
  title: '5 transactions',
  summary: 'Ramen and Uber.',
  version: 1,
  created_at: '2026-06-09T13:41:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-booking-ramen',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-ramen',
        supersedes_revision_id: null,
        summary: 'Ramen',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 128,
          currency: 'HKD',
          description: 'Ramen',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-dining',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-taxi',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-taxi',
        supersedes_revision_id: null,
        summary: 'Uber',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 86,
          currency: 'HKD',
          description: 'Uber',
          date: '2026-06-08',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-izakaya',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-izakaya',
        supersedes_revision_id: null,
        summary: 'Izakaya drinks',
        details: {
          type_display: 'Expense',
          category_display: 'Social',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 264,
          currency: 'HKD',
          description: 'Izakaya drinks',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-social',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-konbini',
      display_order: 4,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-konbini',
        supersedes_revision_id: null,
        summary: 'Convenience store',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 58,
          currency: 'HKD',
          description: 'Convenience store',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
    {
      item_id: 'demo-item-booking-coffee',
      display_order: 5,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking-coffee',
        supersedes_revision_id: null,
        summary: 'Coffee',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 36,
          currency: 'HKD',
          description: 'Coffee',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T13:41:00Z',
      },
    },
  ],
}

/** Instalments are schedules, not twelve mystery charges. */
export const DEMO_INSTALLMENT_GROUP: ProposalGroupView = {
  group_id: 'demo-group-installment',
  kind: 'create_installment',
  status: 'pending',
  title: 'Instalment schedule',
  summary: 'Twelve monthly payments from the usual instalment card.',
  version: 1,
  created_at: '2026-06-09T13:44:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-installment',
      display_order: 1,
      action_type: 'create_installment',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-installment',
        supersedes_revision_id: null,
        summary: 'iPhone 17 Pro',
        details: {
          account_display: 'HSBC Premier Mastercard',
          account_card_network: 'mastercard',
          category_display: 'Shopping / Electronics',
          tags_display: 'Fixed',
          start_date: '2026-01-05',
        },
        impact_snapshot: {},
          payload: {
            name: 'iPhone 17 Pro',
            total_amount: 10_999,
            currency: 'HKD',
            installments_total: 12,
            installment_amount: 916.58,
            frequency: 'monthly',
            start_date: '2026-01-05',
            next_due_date: '2026-07-05',
            account_id: 'demo-acct-red',
            category_id: 'demo-cat-electronics',
            tags: ['Fixed'],
            auto_post: true,
            card_last4: '1638',
          },
        status: 'pending',
        created_at: '2026-06-09T13:44:00Z',
      },
    },
  ],
}

/** Subscriptions are commitments — created, repriced, paused with intent. */
export const DEMO_SUBSCRIPTION_GROUP: ProposalGroupView = {
  group_id: 'demo-group-subscription',
  kind: 'subscription_change',
  status: 'pending',
  title: 'Netflix subscription',
  summary: 'Netflix on HSBC Premier Mastercard, HK$78 per month.',
  version: 1,
  created_at: '2026-06-09T13:47:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-sub-create',
      display_order: 1,
      action_type: 'create_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-create',
        supersedes_revision_id: null,
        summary: 'Netflix',
        details: {
          name: 'Netflix',
          source_url: 'https://www.netflix.com',
          currency: 'HKD',
          frequency: 'monthly',
          billing_anchor_date: '2026-06-15',
          account_id: 'demo-acct-one',
          account_display: '•••• 4821',
          account_card_network: 'mastercard',
          category_id: 'demo-cat-streaming',
          category_display: 'Entertainment / Streaming',
        },
        impact_snapshot: {},
        payload: {
          name: 'Netflix',
          source_url: 'https://www.netflix.com',
          amount: 78,
          currency: 'HKD',
          frequency: 'monthly',
          billing_anchor_date: '2026-06-15',
          account_id: 'demo-acct-one',
          category_id: 'demo-cat-streaming',
          tags: ['Fixed'],
          auto_post: true,
          active: true,
        },
        status: 'pending',
        created_at: '2026-06-09T13:47:00Z',
      },
    },
  ],
}

// --- Budget plan vignette (the budget-build permission component) -------------

export const DEMO_BUDGET_FACTS: FactRow[] = [
  {
    id: 'demo-fact-income',
    source: 'quant',
    kind: 'metric',
    label: 'Average monthly income, last 3 months',
    display_value: 'HK$48,000',
    numeric_value: 48_000,
    currency: 'HKD',
    query_timestamp: FACT_TIMESTAMP,
    tool_name: 'get_income_statement',
    fact_scope: 'user_financial',
  },
]

export const DEMO_BUDGET_VERIFICATIONS: VerifiedClaim[] = DEMO_BUDGET_FACTS.map(verified)

const catStat = (
  categoryId: string,
  mean: number,
  sd: number,
  p75: number,
  p90: number,
  p95: number,
  active = 6,
  zero = 0
) => ({
  category_id: categoryId,
  amount: mean,
  mean_amount: mean,
  standard_deviation_amount: sd,
  variance_amount: sd * sd,
  coefficient_of_variation: mean > 0 ? Number((sd / mean).toFixed(4)) : 0,
  p75_amount: p75,
  p90_amount: p90,
  p95_amount: p95,
  active_months: active,
  zero_months: zero,
})

const tagStat = (
  tag: string,
  mean: number,
  sd: number,
  p75: number,
  p90: number,
  p95: number,
  active = 6,
  zero = 0
) => ({
  tag,
  amount: mean,
  mean_amount: mean,
  standard_deviation_amount: sd,
  variance_amount: sd * sd,
  coefficient_of_variation: mean > 0 ? Number((sd / mean).toFixed(4)) : 0,
  p75_amount: p75,
  p90_amount: p90,
  p95_amount: p95,
  active_months: active,
  zero_months: zero,
})

const BUDGET_STATS_MONTHS = ['2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05']
const BUDGET_THREE_MONTH_WINDOW = ['2026-03', '2026-04', '2026-05']

const BUDGET_CATEGORY_STATS = [
  catStat('demo-cat-rent', 16_800, 0, 16_800, 16_800, 16_800),
  catStat('demo-cat-food', 7_100, 1_400, 7_900, 9_100, 9_800),
  catStat('demo-cat-transport', 1_750, 260, 1_900, 2_150, 2_300),
  catStat('demo-cat-shopping', 3_300, 1_350, 4_100, 5_000, 5_400, 5, 1),
  catStat('demo-cat-subs', 1_180, 90, 1_240, 1_290, 1_320),
  catStat('demo-cat-social', 1_450, 520, 1_750, 2_200, 2_450, 5, 1),
  catStat('demo-cat-travel', 1_900, 1_600, 2_800, 4_300, 5_100, 3, 3),
]

const BUDGET_CATEGORY_THREE_MONTH_AVERAGES = [
  { category_id: 'demo-cat-rent', amount: 16_800 },
  { category_id: 'demo-cat-food', amount: 7_100 },
  { category_id: 'demo-cat-transport', amount: 1_750 },
  { category_id: 'demo-cat-shopping', amount: 3_300 },
  { category_id: 'demo-cat-subs', amount: 1_180 },
  { category_id: 'demo-cat-social', amount: 1_450 },
  { category_id: 'demo-cat-travel', amount: 1_900 },
]

const BUDGET_TAG_STATS = [
  tagStat('Fixed', 18_000, 0, 18_000, 18_000, 18_000),
  tagStat('Everyday', 13_800, 1_900, 14_900, 16_200, 16_800),
  tagStat('Unexpected', 1_600, 1_500, 2_400, 3_500, 4_100, 3, 3),
]

const BUDGET_TAG_THREE_MONTH_AVERAGES = [
  { tag: 'Fixed', amount: 18_000 },
  { tag: 'Everyday', amount: 13_800 },
  { tag: 'Unexpected', amount: 1_600 },
]

/** Two budget scenarios, both statistically defensible, with scope. */
export const DEMO_BUDGET_GROUP: ProposalGroupView = {
  group_id: 'demo-group-budget',
  kind: 'budget_plan',
  status: 'pending',
  title: 'Two budget models',
  summary: '',
  version: 1,
  created_at: '2026-06-09T13:52:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-budget-raise',
      display_order: 1,
      action_type: 'save_budget_plan',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-budget-raise',
        supersedes_revision_id: null,
        summary: 'Raise the monthly cap',
        details: {
          month: '2026-06',
          currency: 'HKD',
          rationale:
            'Anchored to an average income of [ref:demo-fact-income], this raises the June cap from 34,000 to 36,500 HKD. Rent stays fixed at 16,800; food and travel get the room their P75 history says they need, while a 1,400 HKD category buffer and a 2,000 HKD tag buffer absorb tail months instead of breaking the plan.',
          total_amount: 36_500,
          previous_total_amount: 34_000,
          category_allocated_amount: 35_100,
          tag_allocated_amount: 34_500,
          category_buffer: 1_400,
          tag_buffer: 2_000,
          previous_category_allocations: [
            { category_id: 'demo-cat-rent', amount: 16_800 },
            { category_id: 'demo-cat-food', amount: 6_800 },
            { category_id: 'demo-cat-transport', amount: 1_700 },
            { category_id: 'demo-cat-shopping', amount: 3_600 },
            { category_id: 'demo-cat-subs', amount: 1_200 },
            { category_id: 'demo-cat-social', amount: 1_400 },
            { category_id: 'demo-cat-travel', amount: 1_500 },
          ],
          three_month_average_months: BUDGET_THREE_MONTH_WINDOW,
          category_three_month_average_allocations: BUDGET_CATEGORY_THREE_MONTH_AVERAGES,
          allocation_stats_months: BUDGET_STATS_MONTHS,
          category_allocation_stats: BUDGET_CATEGORY_STATS,
          previous_tag_allocations: [
            { tag: 'Fixed', amount: 18_000 },
            { tag: 'Everyday', amount: 13_000 },
            { tag: 'Unexpected', amount: 1_500 },
          ],
          tag_three_month_average_allocations: BUDGET_TAG_THREE_MONTH_AVERAGES,
          tag_allocation_stats: BUDGET_TAG_STATS,
        },
        impact_snapshot: {},
        payload: {
          month: '2026-06',
          title: 'Raise the monthly cap',
          rationale:
            'Anchored to an average income of [ref:demo-fact-income], this raises the June cap from 34,000 to 36,500 HKD. Rent stays fixed at 16,800; food and travel get the room their P75 history says they need, while a 1,400 HKD category buffer and a 2,000 HKD tag buffer absorb tail months instead of breaking the plan.',
          total_amount: 36_500,
          currency: 'HKD',
          allocations: [
            { category_id: 'demo-cat-rent', amount: 16_800 },
            { category_id: 'demo-cat-food', amount: 7_500 },
            { category_id: 'demo-cat-transport', amount: 1_800 },
            { category_id: 'demo-cat-shopping', amount: 3_200 },
            { category_id: 'demo-cat-subs', amount: 1_200 },
            { category_id: 'demo-cat-social', amount: 1_600 },
            { category_id: 'demo-cat-travel', amount: 3_000 },
          ],
          tag_allocations: [
            { tag: 'Fixed', amount: 18_000 },
            { tag: 'Everyday', amount: 13_500 },
            { tag: 'Unexpected', amount: 3_000 },
          ],
        },
        status: 'pending',
        created_at: '2026-06-09T13:52:00Z',
      },
    },
    {
      item_id: 'demo-item-budget-reallocate',
      display_order: 2,
      action_type: 'save_budget_plan',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-budget-reallocate',
        supersedes_revision_id: null,
        summary: 'Reallocate inside the cap',
        details: {
          month: '2026-06',
          currency: 'HKD',
          rationale:
            'Keeps the cap at 36,500 HKD and only moves money inside it: dining rises toward its P75, shopping is deliberately compressed below its average, and social gets honest headroom. For months when you would rather not raise the cap — buffers hold at 1,500 HKD.',
          total_amount: 36_500,
          previous_total_amount: 36_500,
          category_allocated_amount: 35_000,
          tag_allocated_amount: 35_000,
          category_buffer: 1_500,
          tag_buffer: 1_500,
          previous_category_allocations: [
            { category_id: 'demo-cat-rent', amount: 16_800 },
            { category_id: 'demo-cat-food', amount: 7_500 },
            { category_id: 'demo-cat-transport', amount: 1_800 },
            { category_id: 'demo-cat-shopping', amount: 3_200 },
            { category_id: 'demo-cat-subs', amount: 1_200 },
            { category_id: 'demo-cat-social', amount: 1_600 },
            { category_id: 'demo-cat-travel', amount: 3_000 },
          ],
          three_month_average_months: BUDGET_THREE_MONTH_WINDOW,
          category_three_month_average_allocations: BUDGET_CATEGORY_THREE_MONTH_AVERAGES,
          allocation_stats_months: BUDGET_STATS_MONTHS,
          category_allocation_stats: BUDGET_CATEGORY_STATS,
          previous_tag_allocations: [
            { tag: 'Fixed', amount: 18_000 },
            { tag: 'Everyday', amount: 13_500 },
            { tag: 'Unexpected', amount: 3_000 },
          ],
          tag_three_month_average_allocations: BUDGET_TAG_THREE_MONTH_AVERAGES,
          tag_allocation_stats: BUDGET_TAG_STATS,
        },
        impact_snapshot: {},
        payload: {
          month: '2026-06',
          title: 'Reallocate inside the cap',
          rationale:
            'Keeps the cap at 36,500 HKD and only moves money inside it: dining rises toward its P75, shopping is deliberately compressed below its average, and social gets honest headroom. For months when you would rather not raise the cap — buffers hold at 1,500 HKD.',
          total_amount: 36_500,
          currency: 'HKD',
          allocations: [
            { category_id: 'demo-cat-rent', amount: 16_800 },
            { category_id: 'demo-cat-food', amount: 8_200 },
            { category_id: 'demo-cat-transport', amount: 1_800 },
            { category_id: 'demo-cat-shopping', amount: 2_400 },
            { category_id: 'demo-cat-subs', amount: 1_200 },
            { category_id: 'demo-cat-social', amount: 1_800 },
            { category_id: 'demo-cat-travel', amount: 2_800 },
          ],
          tag_allocations: [
            { tag: 'Fixed', amount: 18_000 },
            { tag: 'Everyday', amount: 14_000 },
            { tag: 'Unexpected', amount: 3_000 },
          ],
        },
        status: 'pending',
        created_at: '2026-06-09T13:52:00Z',
      },
    },
  ],
}

// --- Transactions: batch + multi-currency -----------------------------------

/** "A whole afternoon, in one message." — a 3-line batch, income + expenses. */
export const DEMO_BATCH_GROUP: ProposalGroupView = {
  group_id: 'demo-group-batch',
  kind: 'transaction_batch',
  status: 'pending',
  title: '3 transactions',
  summary: 'Three things from one message — parsed, categorised, and mapped to the ledger.',
  version: 1,
  created_at: '2026-06-09T18:10:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-batch-salary',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-salary',
        supersedes_revision_id: null,
        summary: 'June salary',
        details: {
          type_display: 'Income',
          category_display: 'Income / Salary',
          accounts_display: 'To: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'income',
          amount: 48_000,
          currency: 'HKD',
          description: 'June salary',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-salary',
          tags: ['Fixed'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
    {
      item_id: 'demo-item-batch-groceries',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-groceries',
        supersedes_revision_id: null,
        summary: 'Groceries — city’super',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 642,
          currency: 'HKD',
          description: 'Groceries — city’super',
          date: '2026-06-09',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-food',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
    {
      item_id: 'demo-item-batch-taxi',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-batch-taxi',
        supersedes_revision_id: null,
        summary: 'Taxi home',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 110,
          currency: 'HKD',
          description: 'Taxi home',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:10:00Z',
      },
    },
  ],
}

/** "Spent across three currencies. Booked at the executed rate." */
export const DEMO_MULTI_CURRENCY_GROUP: ProposalGroupView = {
  group_id: 'demo-group-multi-currency',
  kind: 'transaction_batch',
  status: 'pending',
  title: '3 multi-currency transactions',
  summary:
    'One trip, three currencies — each posted in its native currency at the executed rate, never silently converted.',
  version: 1,
  created_at: '2026-06-09T18:20:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-fx-jpy',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-jpy',
        supersedes_revision_id: null,
        summary: 'Ramen — Shinjuku',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining / Restaurants',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 5_980,
          currency: 'JPY',
          description: 'Ramen — Shinjuku',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-dining',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
    {
      item_id: 'demo-item-fx-usd',
      display_order: 2,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-usd',
        supersedes_revision_id: null,
        summary: 'Lounge day pass',
        details: {
          type_display: 'Expense',
          category_display: 'Travel',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 59,
          currency: 'USD',
          description: 'Lounge day pass',
          date: '2026-06-08',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-travel',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
    {
      item_id: 'demo-item-fx-hkd',
      display_order: 3,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-fx-hkd',
        supersedes_revision_id: null,
        summary: 'Airport express home',
        details: {
          type_display: 'Expense',
          category_display: 'Transport',
          accounts_display: 'From: HSBC Premier Mastercard',
          date_display: '2026-06-08',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 115,
          currency: 'HKD',
          description: 'Airport express home',
          date: '2026-06-08',
          source_account_id: 'demo-acct-one',
          category_id: 'demo-cat-transport',
          tags: ['Everyday'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:20:00Z',
      },
    },
  ],
}

// --- Instalment settlement (settle_installment) ------------------------------

/** Pay one off early — the schedule closes, the books stay straight. */
export const DEMO_SETTLE_INSTALLMENT_GROUP: ProposalGroupView = {
  group_id: 'demo-group-settle-installment',
  kind: 'settle_installment',
  status: 'pending',
  title: 'Instalment settlement',
  summary: 'Settle the remaining balance early and close the schedule.',
  version: 1,
  created_at: '2026-06-09T18:30:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-settle',
      display_order: 1,
      action_type: 'settle_installment',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-settle',
        supersedes_revision_id: null,
        summary: 'iPhone 17 Pro — settle early',
        details: {
          account_display: '•••• 1638',
          account_card_network: 'mastercard',
          category_display: 'Shopping / Electronics',
          tags_display: 'Fixed',
          start_date: '2026-01-05',
        },
        impact_snapshot: {},
        payload: {
          name: 'iPhone 17 Pro — final settlement',
          total_amount: 5_499,
          currency: 'HKD',
          installments_total: 12,
          installments_remaining: 6,
          installment_amount: 916.58,
          frequency: 'monthly',
          start_date: '2026-01-05',
          next_due_date: '2026-07-05',
          account_id: 'demo-acct-red',
          category_id: 'demo-cat-electronics',
          tags: ['Fixed'],
        },
        status: 'pending',
        created_at: '2026-06-09T18:30:00Z',
      },
    },
  ],
}

// --- Subscription lifecycle (update / pause / resume / delete) ---------------

/** Commitments change — reprice, pause, resume, cancel, all in one lifecycle. */
export const DEMO_SUBSCRIPTION_LIFECYCLE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-subscription-lifecycle',
  kind: 'subscription_change',
  status: 'pending',
  title: 'Subscription lifecycle',
  summary: 'Price, pause, resume, and cancellation changes tied to the recurring charge.',
  version: 1,
  created_at: '2026-06-09T18:40:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-sub-update',
      display_order: 1,
      action_type: 'update_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-update',
        supersedes_revision_id: null,
        summary: 'Reprice Netflix',
        details: {
          subscription_id: 'demo-sub-netflix',
          current_subscription: {
            id: 'demo-sub-netflix',
            name: 'Netflix',
            amount: 78,
            currency: 'HKD',
            frequency: 'monthly',
            billing_anchor_date: '2026-06-15',
            active: true,
          },
          before: { amount: 78, billing_anchor_date: '2026-06-15' },
          after: { amount: 93, billing_anchor_date: '2026-06-15' },
        },
        impact_snapshot: {},
        payload: {
          subscription_id: 'demo-sub-netflix',
          patch: { amount: 93 },
        },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-pause',
      display_order: 2,
      action_type: 'pause_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-pause',
        supersedes_revision_id: null,
        summary: 'Pause Pure Fitness',
        details: {
          subscription_id: 'demo-sub-gym',
          current_subscription: { id: 'demo-sub-gym', name: 'Pure Fitness', active: true },
          before: { active: true },
          after: { active: false },
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-gym' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-resume',
      display_order: 3,
      action_type: 'resume_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-resume',
        supersedes_revision_id: null,
        summary: 'Resume iCloud+',
        details: {
          subscription_id: 'demo-sub-icloud',
          current_subscription: { id: 'demo-sub-icloud', name: 'iCloud+', active: false },
          before: { active: false },
          after: { active: true },
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-icloud' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
    {
      item_id: 'demo-item-sub-delete',
      display_order: 4,
      action_type: 'delete_subscription',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-sub-delete',
        supersedes_revision_id: null,
        summary: 'Cancel an old trial',
        details: {
          subscription_id: 'demo-sub-old',
          current_subscription: {
            id: 'demo-sub-old',
            name: 'Disney+ (unused)',
            amount: 73,
            currency: 'HKD',
          },
          before: { name: 'Disney+ (unused)', amount: 73, currency: 'HKD' },
          after: { deleted: true },
          guardrail:
            'Cancellation removes only the subscription plan. Past transactions and journal entries stay on the books.',
        },
        impact_snapshot: {},
        payload: { subscription_id: 'demo-sub-old' },
        status: 'pending',
        created_at: '2026-06-09T18:40:00Z',
      },
    },
  ],
}

// --- Savings transfer (savings_transfer) -------------------------------------

/** Move money into a goal — tracked as savings, not lost in the noise. */
export const DEMO_SAVINGS_TRANSFER_GROUP: ProposalGroupView = {
  group_id: 'demo-group-savings-transfer',
  kind: 'savings_transfer',
  status: 'pending',
  title: 'Savings transfer',
  summary:
    'Move HK$5,000 into the Tokyo fund. It leaves your current account and lands in a tracked savings goal — both sides recorded.',
  version: 1,
  created_at: '2026-06-09T18:50:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-savings-transfer',
      display_order: 1,
      action_type: 'savings_transfer',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-savings-transfer',
        supersedes_revision_id: null,
        summary: 'Top up the Tokyo fund',
        details: {
          piggy_bank_display: 'Tokyo fund',
          direction: 'deposit',
          from_account_display: 'HSBC Premier Mastercard',
          to_account_display: 'Standard Chartered · Savings',
        },
        impact_snapshot: {},
        payload: {
          description: 'Top up the Tokyo fund',
          piggy_bank_id: 'demo-piggy-tokyo',
          direction: 'deposit',
          amount: 5_000,
          currency: 'HKD',
          from_account_id: 'demo-acct-one',
          to_account_id: 'demo-acct-savings',
        },
        status: 'pending',
        created_at: '2026-06-09T18:50:00Z',
      },
    },
  ],
}

// --- Goals (create_goal / update_goal) ---------------------------------------

/** A goal Vestry can actually measure — primary metric + guardrail, scored from the ledger. */
export const DEMO_GOAL_CREATE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-goal-create',
  kind: 'goal',
  status: 'pending',
  title: 'Emergency fund goal',
  summary:
    'A quantified goal — Vestry scores it from your ledger every night and tells you when it slips.',
  version: 1,
  created_at: '2026-06-09T19:00:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-goal-create',
      display_order: 1,
      action_type: 'create_goal',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-goal-create',
        supersedes_revision_id: null,
        summary: 'Build a six-month safety net',
        details: {
          metric_snapshot: {
            primary_metric: {
              metric_id: 'survival_runway.months',
              current_value: 4.2,
              progress_ratio: 0.7,
              passed: false,
            },
            guardrails: [
              {
                metric_id: 'savings_rate',
                current_value: 16,
                progress_ratio: 0.8,
                passed: false,
              },
            ],
          },
        },
        impact_snapshot: {},
        payload: {
          title: 'Build a six-month safety net',
          status: 'active',
          priority: 'critical',
          scope_type: 'ledger',
          primary_metric: {
            metric_id: 'survival_runway.months',
            operator: 'gte',
            target_value: 6,
            unit: 'months',
            label: 'Emergency runway',
            enabled: true,
          },
          guardrails: [
            {
              metric_id: 'savings_rate',
              operator: 'gte',
              target_value: 20,
              unit: '%',
              label: 'Monthly savings rate',
              enabled: true,
            },
          ],
          target_date: '2026-12-31',
          metadata: {},
        },
        status: 'pending',
        created_at: '2026-06-09T19:00:00Z',
      },
    },
  ],
}

/** Raise the bar on an existing goal — the change, scored before you commit. */
export const DEMO_GOAL_UPDATE_GROUP: ProposalGroupView = {
  group_id: 'demo-group-goal-update',
  kind: 'goal',
  status: 'pending',
  title: 'Goal update',
  summary: 'You’re ahead of plan — raise the target and Vestry re-scores it on the spot.',
  version: 1,
  created_at: '2026-06-09T19:05:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-goal-update',
      display_order: 1,
      action_type: 'update_goal',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-goal-update',
        supersedes_revision_id: null,
        summary: 'Raise the runway target to 8 months',
        details: {
          metric_snapshot: {
            primary_metric: {
              metric_id: 'survival_runway.months',
              current_value: 6.1,
              progress_ratio: 0.76,
              passed: false,
            },
          },
        },
        impact_snapshot: {},
        payload: {
          goal_id: 'demo-goal-safety-net',
          patch: {
            title: 'Build an eight-month safety net',
            primary_metric: {
              metric_id: 'survival_runway.months',
              operator: 'gte',
              target_value: 8,
              unit: 'months',
              label: 'Emergency runway',
              enabled: true,
            },
          },
        },
        status: 'pending',
        created_at: '2026-06-09T19:05:00Z',
      },
    },
  ],
}

/** Offline lookup data so the proposal cards never query the API on the landing page. */
export const DEMO_LOOKUP_DATA: ToolPermissionCardLookupData = {
  accountsData: {
    source_accounts: [
      {
        id: 'demo-acct-red',
        name: '•••• 1638',
        type: 'liability',
        currency_code: 'HKD',
        current_balance: -12_450.32,
        card_network: 'mastercard',
        card_last4: '1638',
      },
      {
        id: 'demo-acct-one',
        name: 'HSBC Premier Mastercard',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 214_580,
        card_network: 'mastercard',
        card_last4: '4821',
      },
      {
        id: 'demo-acct-savings',
        name: 'Standard Chartered · Savings',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 96_000,
      },
    ],
    destination_accounts: [
      {
        id: 'demo-acct-savings',
        name: 'Standard Chartered · Savings',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 96_000,
      },
    ],
  },
  categories: [
    {
      id: 'demo-cat-dining',
      name: 'Restaurants',
      type: 'expense',
      full_path: 'Food & Dining / Restaurants',
    },
    { id: 'demo-cat-salary', name: 'Salary', type: 'income', full_path: 'Income / Salary' },
    {
      id: 'demo-cat-electronics',
      name: 'Electronics',
      type: 'expense',
      full_path: 'Shopping / Electronics',
    },
    {
      id: 'demo-cat-streaming',
      name: 'Streaming',
      type: 'expense',
      full_path: 'Entertainment / Streaming',
    },
    { id: 'demo-cat-rent', name: 'Rent', type: 'expense', full_path: 'Rent' },
    { id: 'demo-cat-food', name: 'Food & Dining', type: 'expense', full_path: 'Food & Dining' },
    { id: 'demo-cat-transport', name: 'Transport', type: 'expense', full_path: 'Transport' },
    { id: 'demo-cat-shopping', name: 'Shopping', type: 'expense', full_path: 'Shopping' },
    { id: 'demo-cat-subs', name: 'Subscriptions', type: 'expense', full_path: 'Subscriptions' },
    { id: 'demo-cat-social', name: 'Social', type: 'expense', full_path: 'Social' },
    { id: 'demo-cat-travel', name: 'Travel', type: 'expense', full_path: 'Travel' },
  ],
  businessTagsData: {
    tags: [
      { tag: 'Fixed', count: 12 },
      { tag: 'Everyday', count: 31 },
      { tag: 'Unexpected', count: 4 },
    ],
    total_transactions_with_business_tag: 47,
  },
}
