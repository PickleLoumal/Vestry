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
  { kind: 'Playbook', text: 'For trip budgets, check the Travel savings Goal first' },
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

export const TOOL_LOG_ROWS = [
  { call: 'get_net_worth()', result: 'HK$214,580 liquid' },
  { call: 'get_burn_rate(months=3)', result: 'HK$32,400 / mo' },
  { call: 'web_search("tokyo costs march")', result: '3 sources' },
  { call: 'Skill("travel-budget")', result: 'playbook loaded' },
] as const

export const AGENTS = [
  {
    name: 'Scout',
    role: 'Reads the outside world.',
    sample: 'tokyo march costs · 3 sources',
  },
  {
    name: 'Quant',
    role: 'Computes from your ledger.',
    sample: 'get_burn_rate → HK$32,400 / mo',
  },
  {
    name: 'Guardian',
    role: 'Re-checks every claim.',
    sample: '3 of 3 figures verified',
  },
  {
    name: 'Strategist',
    role: 'Writes the answer you read.',
    sample: 'every figure cited to source',
  },
] as const
