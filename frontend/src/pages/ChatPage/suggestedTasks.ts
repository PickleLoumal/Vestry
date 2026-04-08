export type SuggestedTask = {
  id: string
  title: string
  prompt: string
  nodes: number
}

export type SuggestedTaskGroup = readonly [SuggestedTask, SuggestedTask, SuggestedTask]

const ANALYST_PROMPT_PREFIX =
  'Act as a rigorous personal finance analyst using my real Vestry data. Use my actual accounts, transactions, budgets, subscriptions, and portfolio data when available. Respond as a concise executive brief with: 1) verdict, 2) key numbers, 3) main drivers, 4) risks or anomalies, and 5) 2-3 concrete actions. If some data is missing, state exactly what is missing and still give the strongest analysis possible.'

const buildPrompt = (body: string): string => `${ANALYST_PROMPT_PREFIX}\n\n${body}`

export const SUGGESTED_TASK_GROUPS: readonly SuggestedTaskGroup[] = [
  [
    {
      id: 'tokyo-trip-liquidity',
      title: 'Can I Afford a Tokyo Trip?',
      nodes: 3,
      prompt: buildPrompt(
        'Model a one-off HKD 30,000 Tokyo trip next month. Use my current cash, cards, and recent expense patterns to estimate the impact on cash flow, liquid runway, and short-term buffers. Tell me whether the trip is financially safe, what I would need to cut to absorb it, and what the downside case looks like if the following month is weak.'
      ),
    },
    {
      id: 'account-health-review',
      title: 'Which Accounts Need Attention?',
      nodes: 2,
      prompt: buildPrompt(
        'Review all of my active accounts like a treasury analyst. Show each account\'s role, current balance, recent inflow/outflow behavior, idle cash, and pressure points. Tell me which accounts are overfunded, underfunded, or structurally misused, and give the 2-3 account moves that would improve control immediately.'
      ),
    },
    {
      id: 'last-month-expense-breakdown',
      title: 'Where Did Money Go Last Month?',
      nodes: 2,
      prompt: buildPrompt(
        'Break down last month\'s total expenses using my actual transaction data. Rank categories and subcategories by amount and share of total, identify the biggest drivers, compare them with the previous month, and distinguish structural spending from one-off spikes.'
      ),
    },
  ],
  [
    {
      id: 'burn-rate-runway-now',
      title: 'What Is My Runway Right Now?',
      nodes: 3,
      prompt: buildPrompt(
        'Calculate my current burn rate and survival runway using recent cash flow and liquid assets. Separate immediate cash runway from total liquid runway, explain what is driving the burn, and tell me whether the current runway is stable, improving, or deteriorating.'
      ),
    },
    {
      id: 'abnormal-expenses-this-month',
      title: 'Any Abnormal Expenses This Month?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan this month\'s spending for abnormal expenses. Compare recent merchants, categories, and ticket sizes against my usual pattern, flag the most suspicious or unusual items, and tell me whether each anomaly looks like noise, seasonality, or a real spending issue.'
      ),
    },
    {
      id: 'portfolio-weekly-check',
      title: 'How Is My Portfolio This Week?',
      nodes: 1,
      prompt: buildPrompt(
        'Summarize how my portfolio performed this week using my current holdings and recent market context. Focus on portfolio-level movement, the main contributors, concentration changes, and whether anything now requires rebalancing or closer monitoring.'
      ),
    },
  ],
  [
    {
      id: 'savings-rate-thirty',
      title: 'How Do I Reach a 30% Savings Rate?',
      nodes: 3,
      prompt: buildPrompt(
        'Analyze my current savings rate and show what it would take to reach a 30% savings rate without unrealistic assumptions. Identify the categories, habits, or account behaviors that matter most, quantify the gap, and recommend the highest-leverage cuts or reallocations.'
      ),
    },
    {
      id: 'spending-trend-twelve-months',
      title: 'What Is My 12-Month Spending Trend?',
      nodes: 2,
      prompt: buildPrompt(
        'Show my spending trend over the last 12 months. Highlight the biggest changes month over month and quarter over quarter, explain which categories are trending structurally higher, and tell me what pattern a disciplined analyst would worry about most.'
      ),
    },
    {
      id: 'subscription-audit',
      title: 'Which Subscriptions Should I Cut?',
      nodes: 2,
      prompt: buildPrompt(
        'Audit all recurring subscriptions and membership-like charges. Estimate annualized cost, cluster them by necessity versus convenience, flag low-value or overlapping services, and tell me which cancellations or downgrades would have the cleanest savings impact.'
      ),
    },
  ],
  [
    {
      id: 'apartment-upgrade-stress-test',
      title: 'Can I Afford +HKD 5k Rent?',
      nodes: 3,
      prompt: buildPrompt(
        'Model the impact of moving to an apartment that costs HKD 5,000 more per month. Show the effect on savings rate, cash flow, runway, and downside resilience, then give me a clear recommendation on whether the lifestyle upgrade is worth the added structural risk.'
      ),
    },
    {
      id: 'emergency-buffer-adequacy',
      title: 'Is My Emergency Buffer Strong Enough?',
      nodes: 2,
      prompt: buildPrompt(
        'Assess whether my emergency buffer is strong enough. Compare my current liquid reserves against 3-month, 6-month, and 12-month expense coverage thresholds, point out the true liquidity gaps, and recommend how I should rebuild or rebalance my buffer.'
      ),
    },
    {
      id: 'fastest-rising-categories',
      title: 'Which Categories Are Rising Fastest?',
      nodes: 2,
      prompt: buildPrompt(
        'Identify the categories rising fastest in my spending. Compare current month, previous month, and recent trailing averages, then tell me which increases are harmless and which ones look like the beginning of a structural leak.'
      ),
    },
  ],
  [
    {
      id: 'big-purchase-funding-plan',
      title: 'Which Account Should Fund a Big Purchase?',
      nodes: 3,
      prompt: buildPrompt(
        'Assume I want to make a discretionary purchase of about HKD 20,000 this month. Analyze which account or funding mix would be the least damaging to liquidity, runway, and portfolio discipline, and explain the trade-offs of spending from cash, card float, or invested assets.'
      ),
    },
    {
      id: 'idle-cash-analysis',
      title: 'How Much Cash Is Sitting Idle?',
      nodes: 2,
      prompt: buildPrompt(
        'Analyze how much of my cash is sitting idle across accounts. Separate emergency reserves from operational cash and true excess cash, then recommend how much could be redeployed or parked more productively without weakening near-term safety.'
      ),
    },
    {
      id: 'fixed-vs-discretionary-split',
      title: 'How Much of My Spending Is Discretionary?',
      nodes: 2,
      prompt: buildPrompt(
        'Break my spending into fixed, semi-fixed, and discretionary layers. Show the share of total spending in each bucket, explain where my flexibility really sits, and tell me what a disciplined cut plan would target first.'
      ),
    },
  ],
  [
    {
      id: 'budget-slippage-review',
      title: 'Which Budgets Are Slipping?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare this month\'s actual spending against my budgets. Show which categories are on pace to overshoot, which budgets look unrealistic, and what corrective actions I should take before month-end if I want to stay in control.'
      ),
    },
    {
      id: 'merchant-spend-creep',
      title: 'Which Merchants Are Driving Spend Creep?',
      nodes: 2,
      prompt: buildPrompt(
        'Find the merchants driving gradual spend creep over the last 90 days. Look for repeated small-to-medium charges that compound, rank the biggest culprits, and tell me which ones deserve intervention first.'
      ),
    },
    {
      id: 'cashflow-by-account',
      title: 'How Is Cash Flow Split Across Accounts?',
      nodes: 2,
      prompt: buildPrompt(
        'Summarize inflows and outflows by account so I can see where money is actually moving. Tell me which accounts are doing the heavy lifting, which ones are operationally noisy, and whether my account structure is helping or hiding the truth.'
      ),
    },
  ],
  [
    {
      id: 'annual-prepay-decision',
      title: 'Should I Prepay Any Subscriptions Annually?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my recurring subscriptions and tell me whether any should be switched from monthly to annual prepay. Compare likely savings, payback period, and liquidity cost, and only recommend annual commitments if the economics are clearly better.'
      ),
    },
    {
      id: 'lifestyle-creep-analysis',
      title: 'Is Lifestyle Creep Eating My Raise?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare income growth versus expense growth over the most recent relevant periods. Tell me whether lifestyle creep is absorbing my gains, which categories are responsible, and whether my higher income is actually translating into better financial strength.'
      ),
    },
    {
      id: 'travel-spending-habit',
      title: 'How Big Is My Travel Spending Habit?',
      nodes: 2,
      prompt: buildPrompt(
        'Analyze my travel-related spending over the last 12 months. Distinguish one-off trips from an emerging recurring habit, quantify the true annual cost, and tell me whether travel is still a controlled indulgence or becoming a structural drag.'
      ),
    },
  ],
  [
    {
      id: 'best-rebalance-move',
      title: 'What Is the Best Rebalance Move Now?',
      nodes: 2,
      prompt: buildPrompt(
        'Assess my current portfolio concentration and tell me the single most rational rebalance move right now. Focus on concentration risk, liquidity, diversification, and whether my current positioning is still aligned with prudent wealth preservation.'
      ),
    },
    {
      id: 'rmb-to-hkd-conversion',
      title: 'Should I Convert RMB to HKD?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my current currency exposure and tell me whether converting RMB holdings to HKD makes sense now. Consider my existing cash needs, asset allocation, concentration risk, and practical currency-matching needs rather than giving a macro-only answer.'
      ),
    },
    {
      id: 'cash-allocation-plan',
      title: 'How Should I Allocate Cash Across Accounts?',
      nodes: 3,
      prompt: buildPrompt(
        'Recommend how I should allocate cash across checking, savings, time deposits, and investable accounts. Optimize for liquidity, resilience, and reasonable yield, and tell me what my target account structure should look like.'
      ),
    },
  ],
  [
    {
      id: 'discretionary-freeze-sixty-days',
      title: 'What If I Freeze Discretionary Spend for 60 Days?',
      nodes: 3,
      prompt: buildPrompt(
        'Model a 60-day freeze on discretionary spending such as shopping, dining out, and entertainment. Estimate the impact on savings, liquidity, and runway, and tell me whether the result would be meaningful or mostly symbolic.'
      ),
    },
    {
      id: 'current-spending-pressure-points',
      title: 'What Are My Current Spending Pressure Points?',
      nodes: 2,
      prompt: buildPrompt(
        'Identify my current spending pressure points. Look at the most recent month-to-date behavior and recent rolling averages, then tell me which categories are most likely to cause regret or budget failure if I do nothing.'
      ),
    },
    {
      id: 'income-drop-twenty-percent',
      title: 'What Breaks First If Income Drops 20%?',
      nodes: 3,
      prompt: buildPrompt(
        'Stress test my finances for a 20% income drop. Show what breaks first, how quickly my runway changes, which categories become unsustainable, and what defensive actions I should take in order of priority.'
      ),
    },
  ],
  [
    {
      id: 'month-end-forecast',
      title: 'Where Will This Month Likely End?',
      nodes: 2,
      prompt: buildPrompt(
        'Based on my current month-to-date pace, forecast where this month is likely to end for total expenses, savings, and major categories. Highlight the largest likely variance from plan and what I can still influence before the month closes.'
      ),
    },
    {
      id: 'spending-clusters',
      title: 'When Do My Big Spending Clusters Happen?',
      nodes: 2,
      prompt: buildPrompt(
        'Find when my biggest spending clusters happen. Analyze whether my large expenses bunch around salary days, weekends, travel windows, or specific merchants, and tell me what pattern matters most for planning.'
      ),
    },
    {
      id: 'next-forty-five-day-safety',
      title: 'Am I Safe Over the Next 45 Days?',
      nodes: 3,
      prompt: buildPrompt(
        'Assess my financial safety over the next 45 days. Use known recurring charges, recent transaction cadence, and current balances to tell me whether cash coverage looks comfortable, tight, or risky, and what I should do preemptively if needed.'
      ),
    },
  ],
  [
    {
      id: 'account-anomaly-scan',
      title: 'Which Accounts Look Anomalous?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan my accounts for anomalous activity or balance behavior. Flag unusual inflow/outflow swings, dormant accounts that suddenly matter, or accounts behaving differently than their intended purpose, and explain what deserves review first.'
      ),
    },
    {
      id: 'avoidable-expenses-last-quarter',
      title: 'What Expenses Were Most Avoidable Last Quarter?',
      nodes: 2,
      prompt: buildPrompt(
        'Look back over the last quarter and identify the most avoidable expenses. Rank them by total impact, tell me which were one-off mistakes versus repeatable leaks, and give me the cleanest opportunities to reduce spending without hurting quality of life.'
      ),
    },
    {
      id: 'build-safety-buffer-faster',
      title: 'How Do I Build a Bigger Safety Buffer Faster?',
      nodes: 3,
      prompt: buildPrompt(
        'Show me how to build a stronger safety buffer faster using my current cash flow. Quantify how long it would take to add 1, 3, and 6 months of extra coverage under different cut or savings scenarios, and recommend the most realistic path.'
      ),
    },
  ],
  [
    {
      id: 'quarterly-money-brief',
      title: 'My Quarterly Money Brief',
      nodes: 2,
      prompt: buildPrompt(
        'Give me a quarterly executive brief on my finances. Summarize cash flow, savings rate, expense trend, account health, and any meaningful changes in portfolio or risk posture, as if you were briefing a disciplined operator on financial control.'
      ),
    },
    {
      id: 'budget-reset-recommendations',
      title: 'Which Budgets Need to Be Reset?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my recent spending behavior and tell me which budgets should be reset upward, downward, or restructured entirely. Separate unrealistic budgets from discipline problems so the plan becomes more useful rather than more permissive.'
      ),
    },
    {
      id: 'highest-leverage-move-this-month',
      title: 'What Is the Highest-Leverage Move This Month?',
      nodes: 1,
      prompt: buildPrompt(
        'Looking across my accounts, spending, runway, budgets, subscriptions, and portfolio, tell me the single highest-leverage financial move I should make this month. Justify it with actual numbers and explain why it beats the next two alternatives.'
      ),
    },
  ],
] as const

const SUGGESTED_TASK_GROUP_STORAGE_KEY = 'vestry.chat.suggested-task-group-index'

const getStorage = (): Pick<Storage, 'getItem' | 'setItem'> | null => {
  if (typeof globalThis === 'undefined' || !('localStorage' in globalThis)) {
    return null
  }
  return globalThis.localStorage
}

const normalizeGroupIndex = (raw: string | null, groupCount: number): number => {
  if (groupCount <= 0) {
    return 0
  }
  const parsed = Number.parseInt(raw ?? '', 10)
  return Number.isFinite(parsed) && parsed >= 0 ? parsed % groupCount : 0
}

/** Reads persisted cursor, returns group index for this mount, advances cursor for the next full page load. */
export function consumeInitialSuggestedGroupIndex(): number {
  if (SUGGESTED_TASK_GROUPS.length === 0) {
    return 0
  }

  const storage = getStorage()
  if (!storage) {
    return 0
  }

  try {
    const groupIndex = normalizeGroupIndex(
      storage.getItem(SUGGESTED_TASK_GROUP_STORAGE_KEY),
      SUGGESTED_TASK_GROUPS.length
    )
    storage.setItem(
      SUGGESTED_TASK_GROUP_STORAGE_KEY,
      String((groupIndex + 1) % SUGGESTED_TASK_GROUPS.length)
    )
    return groupIndex
  } catch {
    return 0
  }
}

/** After showing `displayIndex`, persist so the next visit continues the rotation. */
export function persistNextSuggestedGroupCursor(displayIndex: number): void {
  const storage = getStorage()
  if (!storage || SUGGESTED_TASK_GROUPS.length === 0) {
    return
  }
  try {
    storage.setItem(
      SUGGESTED_TASK_GROUP_STORAGE_KEY,
      String((displayIndex + 1) % SUGGESTED_TASK_GROUPS.length)
    )
  } catch {
    /* ignore */
  }
}

export const getRotatingSuggestedTaskGroup = (): readonly SuggestedTask[] => {
  const idx = consumeInitialSuggestedGroupIndex()
  return SUGGESTED_TASK_GROUPS[idx] ?? []
}
