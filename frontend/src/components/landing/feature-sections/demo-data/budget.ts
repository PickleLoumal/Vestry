import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'

const FACT_TIMESTAMP = '2026-06-08T09:30:00Z'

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

export const BUDGET_APPROVAL_DEMO = {
  title: 'Subscription renewal',
  subtitle: 'Budget pace impact',
  amount: 'HK$25,000',
  headline: 'This bill takes committed spend to 95%.',
  contextTitle: 'See the budget impact in context.',
  contextBody:
    'Each recurring bill is measured against remaining room, committed spend, and month-end risk.',
} as const

export const DEMO_APPROVAL_PACE_PLAN: BudgetPlanResponse = {
  month: '2026-06',
  source_type: 'template',
  effective_month: '2026-06',
  total_amount: 100000,
  currency: 'HKD',
  allocated_amount: 100000,
  tag_allocated_amount: 92000,
  unallocated_amount: 0,
  spent: 92000,
  remaining: 8000,
  utilization_pct: 92,
  period_start: '2026-06-01',
  period_end: '2026-06-30',
  as_of_date: '2026-06-15',
  period_day_count: 30,
  elapsed_day_count: 15,
  remaining_day_count: 15,
  period_daily_budget_amount: 3333.33,
  daily_budget_amount: 533.33,
  pace: {
    status: 'deficit',
    expected_amount: 50000,
    expected_pct: 50,
    actual_pct: 95,
    delta_pct: 45,
    reserve_amount: 0,
    deficit_amount: 45000,
    expected_basis: 'historical_blend',
    historical_blend_weight: 0.52,
    projected_month_end_amount: 108000,
    projected_remaining_spend: 13000,
    headroom_ratio: 0.38,
    eta_date: '2026-06-16',
    eta_status: 'runs_out_before_month_end',
    eta_basis: 'historical',
    projection_method: 'historical',
    historical_risk_pct: 91.7,
    historical_risk_band: 'critical',
    historical_sample_count: 6,
    historical_expected_sample_count: 6,
    historical_expected_required_sample_count: 3,
    historical_required_sample_count: 5,
    historical_effective_sample_count: 4.8,
    historical_window_months: 6,
    historical_projected_p25_amount: 104000,
    historical_projected_p50_amount: 108000,
    historical_projected_p75_amount: 114000,
    historical_eta_date: '2026-06-16',
    historical_unavailable_reason: null,
  },
  categories: [],
  tags: [],
}

export const BUDGET_STAT_ROWS: { label: string; value: string }[] = [
  { label: 'Mean', value: 'HK$7,100' },
  { label: 'SD', value: '±HK$1,400' },
  { label: 'P75 target', value: 'HK$7,900' },
  { label: 'P90 reserve', value: 'HK$9,100' },
  { label: 'P95 tail', value: 'HK$9,800' },
  { label: 'Sample', value: '6 of 6 mo' },
]

export const BUDGET_STATS_FOOTER =
  'Target set at P75 — every figure defended against your own distribution'

export const BUDGET_SCENARIOS = [
  {
    name: 'Raise the cap',
    total: 'HK$36,500',
    delta: '+2,500',
    note: 'Food and travel get the room their P75 history asks for.',
  },
  {
    name: 'Reallocate inside',
    total: 'HK$36,500',
    delta: null,
    note: 'Same cap — dining rises, shopping compresses below its mean.',
  },
] as const

export const BUDGET_SCENARIO_SCOPES = ['This month', 'From now onward'] as const

export const BUDGET_RISK_DEMO = {
  label: 'June · paced live',
  used: '95% used',
  paceLabel: 'Pace',
  paceValue: '45% over',
  runsOutLabel: 'Runs out',
  runsOutValue: '~Jun 16',
  footer: 'Critical · 92% run-out risk — matched across 6 of 6 past months',
} as const

export const BUDGET_PACE_TICKS = 40
export const BUDGET_PACE_FILLED = Math.round(0.95 * BUDGET_PACE_TICKS)
export const BUDGET_PACE_MARKER = Math.round(0.5 * BUDGET_PACE_TICKS) - 1
