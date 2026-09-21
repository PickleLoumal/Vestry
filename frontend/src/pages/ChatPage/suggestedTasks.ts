export type SuggestedTask = {
  id: string
  title: string
  prompt: string
  nodes: number
}

export type SuggestedTaskGroup = readonly [SuggestedTask, SuggestedTask, SuggestedTask]

/** How many suggestion chips to show at once in chat empty state. */
export const SUGGESTED_TASK_PICK_COUNT = 5

export const SUGGESTED_TASK_GROUPS: readonly SuggestedTaskGroup[] = [
  [
    {
      id: 'large-purchase-liquidity',
      title: 'Large purchase affordability',
      nodes: 3,
      prompt:
        'What is the largest discretionary purchase I can safely make next month? Check my cash, card balances, and recent spending pace, then show what the purchase does to monthly cash flow and liquid runway. If it only works with cutbacks, name the categories and amounts.',
    },
    {
      id: 'account-health-review',
      title: 'Account health check',
      nodes: 2,
      prompt:
        'Review every active account: balance, recent inflows and outflows, and idle cash. Flag any account that is overfunded, underfunded, or drifting from its purpose, and give me the cleanup moves with the largest effect.',
    },
    {
      id: 'last-month-expense-breakdown',
      title: "Last month's spending",
      nodes: 2,
      prompt:
        "Break down last month's expenses. Rank the top categories with amounts, compare each against the month before, and split structural everyday costs from one-off spikes so I can see my real monthly baseline.",
    },
  ],
  [
    {
      id: 'burn-rate-runway-now',
      title: 'Financial runway',
      nodes: 3,
      prompt:
        'Calculate my current burn rate and runway from cash and liquid assets. Separate cash-only runway from total liquid runway, identify what drives the burn, and compare against the prior few months so I can see which direction this is heading.',
    },
    {
      id: 'abnormal-expenses-this-month',
      title: 'Unusual spending',
      nodes: 2,
      prompt:
        "Scan this month's spending for anything that breaks my usual pattern. Compare merchants, categories, and transaction sizes against my recent baseline, and for each outlier say whether it looks seasonal, one-off, or the start of a leak.",
    },
    {
      id: 'portfolio-weekly-check',
      title: 'Weekly investment performance',
      nodes: 1,
      prompt:
        'How did my portfolio do this week? Give the return, the main drivers by position, and any drift in my asset mix. Only suggest a rebalance if the drift actually warrants one.',
    },
  ],
  [
    {
      id: 'savings-rate-thirty',
      title: '30% savings plan',
      nodes: 3,
      prompt:
        'What is my current savings rate, and what would it take to reach 30%? Quantify the gap in dollars per month, then rank the changes by impact versus effort. Skip anything that would require an unrealistic lifestyle change.',
    },
    {
      id: 'spending-trend-twelve-months',
      title: 'Annual spending trends',
      nodes: 2,
      prompt:
        'Walk through my spending over the past twelve months. Point out the biggest month-to-month and quarter-to-quarter shifts, name the categories climbing structurally, and tell me which trend deserves attention first.',
    },
    {
      id: 'subscription-audit',
      title: 'Subscription audit',
      nodes: 2,
      prompt:
        'Audit my recurring subscriptions and memberships. Total the annual cost, sort them into essential and optional, flag overlapping services, and rank the cuts or downgrades by savings per year.',
    },
  ],
  [
    {
      id: 'apartment-upgrade-stress-test',
      title: 'Rent increase affordability',
      nodes: 3,
      prompt:
        "Model a HK$5,000 monthly rent increase. Show the new savings rate, monthly cash flow, and liquid runway next to today's numbers, then give me a straight recommendation on whether the upgrade is worth the pressure.",
    },
    {
      id: 'emergency-buffer-adequacy',
      title: 'Emergency fund coverage',
      nodes: 2,
      prompt:
        'Is my emergency fund big enough for how I actually live? Compare my liquid reserves against 3, 6, and 12 months of typical expenses, state which threshold I clear today, and lay out how to close any gap.',
    },
    {
      id: 'fastest-rising-categories',
      title: 'Overspending hotspots',
      nodes: 2,
      prompt:
        'Which spending categories are rising fastest? Compare this month against last month and my trailing average, with the change for each. Separate temporary noise from structural increases and tell me which leak to plug first.',
    },
  ],
  [
    {
      id: 'big-purchase-funding-plan',
      title: 'Large purchase funding',
      nodes: 3,
      prompt:
        'I am considering a HK$20,000 discretionary purchase this month. Compare funding it from cash, credit, or investments, with the cost and liquidity impact of each route, and recommend one with the reasoning.',
    },
    {
      id: 'idle-cash-analysis',
      title: 'Idle cash review',
      nodes: 2,
      prompt:
        'How much of my cash is idle? Set aside the emergency fund and normal operating float, then show what is left over and where that excess could earn more without touching my short-term safety.',
    },
    {
      id: 'fixed-vs-discretionary-split',
      title: 'Optional spending',
      nodes: 2,
      prompt:
        'Split my typical monthly spending into fixed bills, semi-fixed costs, and pure discretionary. Show the amount and share of each bucket so I can see how much flexibility I really have, and rank where I would cut first if I had to.',
    },
  ],
  [
    {
      id: 'budget-slippage-review',
      title: 'Budget overrun risks',
      nodes: 2,
      prompt:
        'Compare month-to-date spending against my active budgets. For each category heading for an overrun, project the end-of-month figure, say whether the problem is the spending or an unrealistic budget, and suggest what to adjust before the month closes.',
    },
    {
      id: 'merchant-spend-creep',
      title: 'Top-cost merchants',
      nodes: 2,
      prompt:
        'Which merchants drove my spending over the last 90 days? Rank them by total, watch for small recurring charges that quietly add up, and tell me which ones to cut first.',
    },
    {
      id: 'cashflow-by-account',
      title: 'Cash flow between accounts',
      nodes: 2,
      prompt:
        'Map cash inflows and outflows for each account. Show which accounts do the real work, which just add noise, and whether the current setup is helping me or costing me.',
    },
  ],
  [
    {
      id: 'annual-prepay-decision',
      title: 'Annual subscription prepayment',
      nodes: 2,
      prompt:
        'Check whether switching any of my subscriptions from monthly to annual billing is worth it. For each candidate, weigh the annual savings and payback period against the upfront cash, and only recommend the ones where the math clearly wins.',
    },
    {
      id: 'lifestyle-creep-analysis',
      title: 'Lifestyle creep',
      nodes: 2,
      prompt:
        'Compare my income growth against my expense growth over the recent period. If lifestyle creep is absorbing the gains, show which categories and by how much, and whether the extra income is actually turning into net worth.',
    },
    {
      id: 'category-spending-habits',
      title: 'Category spending habits',
      nodes: 2,
      prompt:
        'Find the categories where one-off expenses have become recurring habits over the past year. Rank their annual cost and show which patterns are now a structural drag on savings.',
    },
  ],
  [
    {
      id: 'best-rebalance-move',
      title: 'Portfolio rebalancing',
      nodes: 2,
      prompt:
        'Review my investment mix and name the single most sensible rebalancing move right now. Judge it on concentration risk and liquidity, and show the before-and-after allocation so I can see what actually changes.',
    },
    {
      id: 'rmb-to-hkd-conversion',
      title: 'RMB to HKD conversion',
      nodes: 2,
      prompt:
        'Given my cash currency mix, does converting RMB to HKD make sense right now? Base the answer on my actual liquidity needs in each currency and my concentration risk, not on general macro calls, and say how much to convert if the answer is yes.',
    },
    {
      id: 'cash-allocation-plan',
      title: 'Cash allocation',
      nodes: 3,
      prompt:
        "Propose target balances for my cash across checking, savings, term deposits, and investment accounts. Balance liquidity against yield and safety, show each target next to today's balance, and list the transfers that get me there.",
    },
  ],
  [
    {
      id: 'discretionary-freeze-sixty-days',
      title: '60-day spending freeze',
      nodes: 3,
      prompt:
        'Model a 60-day pause on non-essential spending such as shopping, dining out, and entertainment. Estimate the cash saved from my actual discretionary run rate and the effect on runway, then give an honest view on whether the gain justifies the effort.',
    },
    {
      id: 'current-spending-pressure-points',
      title: 'Budget risk review',
      nodes: 2,
      prompt:
        'Where is my spending under the most pressure right now? Use recent daily spending and rolling averages to find the categories most likely to blow their budget this month, and say what early signal to watch in each one.',
    },
    {
      id: 'income-drop-twenty-percent',
      title: '20% income drop',
      nodes: 3,
      prompt:
        'Stress test a 20% drop in my income. Show what breaks first, how fast the runway shrinks, and which expenses stop being sustainable. End with a defensive cut list ordered by savings and how easily I could live with each cut.',
    },
  ],
  [
    {
      id: 'month-end-forecast',
      title: 'Month-end spending forecast',
      nodes: 2,
      prompt:
        'Project where this month lands based on my spending pace so far: total expenses, savings, and the key categories. Flag where the biggest overshoots are likely and what I can still change in the days left.',
    },
    {
      id: 'spending-clusters',
      title: 'Large expense timing',
      nodes: 2,
      prompt:
        'Find timing patterns in my largest expenses. Do they cluster around payday, weekends, trips, or particular merchants? Say what the pattern means for how I should pace my spending.',
    },
    {
      id: 'next-forty-five-day-safety',
      title: '45-day financial outlook',
      nodes: 3,
      prompt:
        'Assess my cash safety for the next 45 days. Line up upcoming bills and my usual spending cadence against current balances, rate the coverage as safe, tight, or risky, and name any preemptive move worth making now.',
    },
  ],
  [
    {
      id: 'account-anomaly-scan',
      title: 'Account anomaly scan',
      nodes: 2,
      prompt:
        'Scan my accounts for unusual activity: unexpected inflows or outflows, balance swings, dormant accounts waking up, or accounts drifting from their purpose. Rank the findings by how urgently I should look at them.',
    },
    {
      id: 'avoidable-expenses-last-quarter',
      title: 'Avoidable expenses',
      nodes: 2,
      prompt:
        "Go through last quarter's transactions and pull out the most avoidable expenses. Rank them by cost, split one-off splurges from recurring habits, and point to the cuts that save the most with the least pain.",
    },
    {
      id: 'build-safety-buffer-faster',
      title: 'Emergency fund growth',
      nodes: 3,
      prompt:
        'What is the fastest realistic way to build a thicker cash buffer? Model a few savings rates and show how long each takes to add 1, 3, and 6 months of extra coverage, then recommend the path that best fits my actual spending.',
    },
  ],
  [
    {
      id: 'quarterly-money-brief',
      title: 'Quarterly financial recap',
      nodes: 2,
      prompt:
        'Write my quarterly money brief: cash flow, savings rate, spending trends, account balances, and portfolio changes versus the prior quarter. Treat me like a business partner who wants the honest picture, including what went wrong.',
    },
    {
      id: 'budget-reset-recommendations',
      title: 'Budget reset',
      nodes: 2,
      prompt:
        'Test my budgets against how I actually spend. Say which to raise, lower, or scrap, with the numbers behind each call, and separate budgets that were never realistic from places where I genuinely need more discipline.',
    },
    {
      id: 'highest-leverage-move-this-month',
      title: 'Highest-impact money move',
      nodes: 1,
      prompt:
        'Across my accounts, spending, runway, budgets, subscriptions, and portfolio, what single move this month has the highest impact? Quantify the payoff with my actual numbers and explain why it beats the runner-up.',
    },
  ],
] as const

export const ALL_SUGGESTED_TASKS: readonly SuggestedTask[] = SUGGESTED_TASK_GROUPS.flat()

function shuffleInPlace<T>(items: T[], random: () => number): void {
  for (let i = items.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1))
    const tmp = items[i]!
    items[i] = items[j]!
    items[j] = tmp
  }
}

/**
 * Random subset of existing suggestions (no new prompts). Uniform shuffle of the pool, then take `count`.
 */
export function pickRandomSuggestedTasks(
  count = SUGGESTED_TASK_PICK_COUNT,
  random: () => number = Math.random
): SuggestedTask[] {
  const n = ALL_SUGGESTED_TASKS.length
  if (n === 0) return []
  const k = Math.min(Math.max(0, count), n)
  const pool = ALL_SUGGESTED_TASKS.slice() as SuggestedTask[]
  shuffleInPlace(pool, random)
  return pool.slice(0, k)
}

/** @deprecated Use `pickRandomSuggestedTasks()` — group rotation was removed in favor of random picks. */
export function getRotatingSuggestedTaskGroup(): readonly SuggestedTask[] {
  return pickRandomSuggestedTasks()
}
