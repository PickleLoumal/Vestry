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
  confidence: 0.98,
  tooltip: `Matches ${fact.tool_name ?? 'ledger'} output exactly`,
})

export const DEMO_VERIFICATIONS: Record<string, VerifiedClaim> = {
  liquid: verified(DEMO_FACTS.liquid),
  burn: verified(DEMO_FACTS.burn),
  trip: verified(DEMO_FACTS.trip),
}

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
        question: '“300 on dinner last night” — which card, and which currency?',
        header: 'Before this is booked',
        multiSelect: false,
        options: [
          {
            label: 'HK$300 on HSBC Red',
            description: 'your usual card for dining',
          },
          {
            label: 'US$300 on HSBC One',
            description: 'you used this card here once in April',
          },
        ],
      },
    ],
  },
}

// --- Proposal vignettes (real ToolPermissionCard, proposal-group form) --------

/** "Say it. It's booked." — one sentence becomes one pending journal entry. */
export const DEMO_BOOKING_GROUP: ProposalGroupView = {
  group_id: 'demo-group-booking',
  kind: 'transaction_batch',
  status: 'pending',
  title: '1 transaction ready',
  summary:
    'Parsed from one sentence — account, category and the executed JP¥→HK$ rate. Nothing posts until you approve.',
  version: 1,
  created_at: '2026-06-09T13:41:00Z',
  approved_at: null,
  executed_at: null,
  expires_at: null,
  items: [
    {
      item_id: 'demo-item-booking',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      legacy_proposal_id: null,
      current_revision: {
        revision_id: 'demo-rev-booking',
        supersedes_revision_id: null,
        summary: 'Ichiran — Shibuya',
        details: {
          type_display: 'Expense',
          category_display: 'Food & Dining / Restaurants',
          accounts_display: 'From: HSBC Red',
          date_display: '2026-06-09',
        },
        impact_snapshot: {},
        payload: {
          type: 'expense',
          amount: 5_980,
          currency: 'JPY',
          description: 'Ichiran — Shibuya',
          date: '2026-06-09',
          source_account_id: 'demo-acct-red',
          category_id: 'demo-cat-dining',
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
  title: '1 instalment ready',
  summary: 'Review and approve the instalment schedule below.',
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
          account_display: '•••• 1638',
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
  title: '1 subscription ready',
  summary: 'Review and approve the subscription below.',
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
          category_id: 'demo-cat-streaming',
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
          auto_post: false,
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

/** Two budget scenarios, both statistically defensible — you pick one, with scope. */
export const DEMO_BUDGET_GROUP: ProposalGroupView = {
  group_id: 'demo-group-budget',
  kind: 'budget_plan',
  status: 'pending',
  title: '2 budget plan options ready',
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
      },
      {
        id: 'demo-acct-one',
        name: 'HSBC One',
        type: 'asset',
        currency_code: 'HKD',
        current_balance: 214_580,
      },
    ],
    destination_accounts: [],
  },
  categories: [
    {
      id: 'demo-cat-dining',
      name: 'Restaurants',
      type: 'expense',
      full_path: 'Food & Dining / Restaurants',
    },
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
