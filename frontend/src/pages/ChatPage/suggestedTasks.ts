export type SuggestedTask = {
  id: string
  title: string
  prompt: string
  nodes: number
}

export type SuggestedTaskGroup = readonly [SuggestedTask, SuggestedTask, SuggestedTask]

/** How many suggestion chips to show at once in chat empty state. */
export const SUGGESTED_TASK_PICK_COUNT = 5

const ANALYST_PROMPT_PREFIX =
  'Act as a rigorous personal finance analyst using my real Vestry data. Use my actual accounts, transactions, budgets, subscriptions, and portfolio data when available. Respond as a concise executive brief with: 1) verdict, 2) key numbers, 3) main drivers, 4) risks or anomalies, and 5) 2-3 concrete actions. If some data is missing, state exactly what is missing and still give the strongest analysis possible.'

const buildPrompt = (body: string): string => `${ANALYST_PROMPT_PREFIX}\n\n${body}`

export const SUGGESTED_TASK_GROUPS: readonly SuggestedTaskGroup[] = [
  [
    {
      id: 'tokyo-trip-liquidity',
      title: 'Could I realistically afford a Tokyo trip next month?',
      nodes: 3,
      prompt: buildPrompt(
        'Model a one-off HKD 30,000 Tokyo trip next month. Use my current cash, cards, and recent expense patterns to estimate the impact on cash flow, liquid runway, and short-term buffers. Tell me whether the trip is financially safe, what I would need to cut to absorb it, and what the downside case looks like if the following month is weak.'
      ),
    },
    {
      id: 'account-health-review',
      title: 'Which accounts deserve a closer look right now?',
      nodes: 2,
      prompt: buildPrompt(
        'Review all of my active accounts like a treasury analyst. Show each account\'s role, current balance, recent inflow/outflow behavior, idle cash, and pressure points. Tell me which accounts are overfunded, underfunded, or structurally misused, and give the 2-3 account moves that would improve control immediately.'
      ),
    },
    {
      id: 'last-month-expense-breakdown',
      title: 'Help me see where my money actually went last month.',
      nodes: 2,
      prompt: buildPrompt(
        'Break down last month\'s total expenses using my actual transaction data. Rank categories and subcategories by amount and share of total, identify the biggest drivers, compare them with the previous month, and distinguish structural spending from one-off spikes.'
      ),
    },
  ],
  [
    {
      id: 'burn-rate-runway-now',
      title: 'How much runway do I actually have at the moment?',
      nodes: 3,
      prompt: buildPrompt(
        'Calculate my current burn rate and survival runway using recent cash flow and liquid assets. Separate immediate cash runway from total liquid runway, explain what is driving the burn, and tell me whether the current runway is stable, improving, or deteriorating.'
      ),
    },
    {
      id: 'abnormal-expenses-this-month',
      title: 'Has anything looked off in this month’s spending?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan this month\'s spending for abnormal expenses. Compare recent merchants, categories, and ticket sizes against my usual pattern, flag the most suspicious or unusual items, and tell me whether each anomaly looks like noise, seasonality, or a real spending issue.'
      ),
    },
    {
      id: 'portfolio-weekly-check',
      title: 'Give me a plain-language read on how my portfolio did this week.',
      nodes: 1,
      prompt: buildPrompt(
        'Summarize how my portfolio performed this week using my current holdings and recent market context. Focus on portfolio-level movement, the main contributors, concentration changes, and whether anything now requires rebalancing or closer monitoring.'
      ),
    },
  ],
  [
    {
      id: 'savings-rate-thirty',
      title: 'What would it realistically take for me to hit a 30% savings rate?',
      nodes: 3,
      prompt: buildPrompt(
        'Analyze my current savings rate and show what it would take to reach a 30% savings rate without unrealistic assumptions. Identify the categories, habits, or account behaviors that matter most, quantify the gap, and recommend the highest-leverage cuts or reallocations.'
      ),
    },
    {
      id: 'spending-trend-twelve-months',
      title: 'How has my spending been trending over the last twelve months?',
      nodes: 2,
      prompt: buildPrompt(
        'Show my spending trend over the last 12 months. Highlight the biggest changes month over month and quarter over quarter, explain which categories are trending structurally higher, and tell me what pattern a disciplined analyst would worry about most.'
      ),
    },
    {
      id: 'subscription-audit',
      title: 'Which subscriptions are probably not pulling their weight?',
      nodes: 2,
      prompt: buildPrompt(
        'Audit all recurring subscriptions and membership-like charges. Estimate annualized cost, cluster them by necessity versus convenience, flag low-value or overlapping services, and tell me which cancellations or downgrades would have the cleanest savings impact.'
      ),
    },
  ],
  [
    {
      id: 'apartment-upgrade-stress-test',
      title: 'If rent went up by HK$5k, could I still breathe financially?',
      nodes: 3,
      prompt: buildPrompt(
        'Model the impact of moving to an apartment that costs HKD 5,000 more per month. Show the effect on savings rate, cash flow, runway, and downside resilience, then give me a clear recommendation on whether the lifestyle upgrade is worth the added structural risk.'
      ),
    },
    {
      id: 'emergency-buffer-adequacy',
      title: 'Is my emergency cushion actually solid enough for how I live?',
      nodes: 2,
      prompt: buildPrompt(
        'Assess whether my emergency buffer is strong enough. Compare my current liquid reserves against 3-month, 6-month, and 12-month expense coverage thresholds, point out the true liquidity gaps, and recommend how I should rebuild or rebalance my buffer.'
      ),
    },
    {
      id: 'fastest-rising-categories',
      title: 'What spending categories are creeping up the fastest?',
      nodes: 2,
      prompt: buildPrompt(
        'Identify the categories rising fastest in my spending. Compare current month, previous month, and recent trailing averages, then tell me which increases are harmless and which ones look like the beginning of a structural leak.'
      ),
    },
  ],
  [
    {
      id: 'big-purchase-funding-plan',
      title: 'I’m thinking about a ~HK$20k purchase—what’s the least painful way to fund it?',
      nodes: 3,
      prompt: buildPrompt(
        'Assume I want to make a discretionary purchase of about HKD 20,000 this month. Analyze which account or funding mix would be the least damaging to liquidity, runway, and portfolio discipline, and explain the trade-offs of spending from cash, card float, or invested assets.'
      ),
    },
    {
      id: 'idle-cash-analysis',
      title: 'How much of my cash is basically doing nothing?',
      nodes: 2,
      prompt: buildPrompt(
        'Analyze how much of my cash is sitting idle across accounts. Separate emergency reserves from operational cash and true excess cash, then recommend how much could be redeployed or parked more productively without weakening near-term safety.'
      ),
    },
    {
      id: 'fixed-vs-discretionary-split',
      title: 'Roughly how much of what I spend is actually optional?',
      nodes: 2,
      prompt: buildPrompt(
        'Break my spending into fixed, semi-fixed, and discretionary layers. Show the share of total spending in each bucket, explain where my flexibility really sits, and tell me what a disciplined cut plan would target first.'
      ),
    },
  ],
  [
    {
      id: 'budget-slippage-review',
      title: 'Which budgets am I on track to miss this month?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare this month\'s actual spending against my budgets. Show which categories are on pace to overshoot, which budgets look unrealistic, and what corrective actions I should take before month-end if I want to stay in control.'
      ),
    },
    {
      id: 'merchant-spend-creep',
      title: 'Which merchants keep nibbling away at my budget over time?',
      nodes: 2,
      prompt: buildPrompt(
        'Find the merchants driving gradual spend creep over the last 90 days. Look for repeated small-to-medium charges that compound, rank the biggest culprits, and tell me which ones deserve intervention first.'
      ),
    },
    {
      id: 'cashflow-by-account',
      title: 'Help me picture how cash actually flows across my accounts.',
      nodes: 2,
      prompt: buildPrompt(
        'Summarize inflows and outflows by account so I can see where money is actually moving. Tell me which accounts are doing the heavy lifting, which ones are operationally noisy, and whether my account structure is helping or hiding the truth.'
      ),
    },
  ],
  [
    {
      id: 'annual-prepay-decision',
      title: 'Would annual prepay on any subscriptions actually save me money?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my recurring subscriptions and tell me whether any should be switched from monthly to annual prepay. Compare likely savings, payback period, and liquidity cost, and only recommend annual commitments if the economics are clearly better.'
      ),
    },
    {
      id: 'lifestyle-creep-analysis',
      title: 'Has lifestyle creep been quietly eating whatever I earn extra?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare income growth versus expense growth over the most recent relevant periods. Tell me whether lifestyle creep is absorbing my gains, which categories are responsible, and whether my higher income is actually translating into better financial strength.'
      ),
    },
    {
      id: 'travel-spending-habit',
      title: 'How heavy is travel spending for me, really, over the past year?',
      nodes: 2,
      prompt: buildPrompt(
        'Analyze my travel-related spending over the last 12 months. Distinguish one-off trips from an emerging recurring habit, quantify the true annual cost, and tell me whether travel is still a controlled indulgence or becoming a structural drag.'
      ),
    },
  ],
  [
    {
      id: 'best-rebalance-move',
      title: 'If I rebalanced once, what’s the most sensible move right now?',
      nodes: 2,
      prompt: buildPrompt(
        'Assess my current portfolio concentration and tell me the single most rational rebalance move right now. Focus on concentration risk, liquidity, diversification, and whether my current positioning is still aligned with prudent wealth preservation.'
      ),
    },
    {
      id: 'rmb-to-hkd-conversion',
      title: 'Given my situation, does converting RMB to HKD still make sense?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my current currency exposure and tell me whether converting RMB holdings to HKD makes sense now. Consider my existing cash needs, asset allocation, concentration risk, and practical currency-matching needs rather than giving a macro-only answer.'
      ),
    },
    {
      id: 'cash-allocation-plan',
      title: 'How would you spread my cash across accounts if you were me?',
      nodes: 3,
      prompt: buildPrompt(
        'Recommend how I should allocate cash across checking, savings, time deposits, and investable accounts. Optimize for liquidity, resilience, and reasonable yield, and tell me what my target account structure should look like.'
      ),
    },
  ],
  [
    {
      id: 'discretionary-freeze-sixty-days',
      title: 'What would happen if I pressed pause on discretionary spending for 60 days?',
      nodes: 3,
      prompt: buildPrompt(
        'Model a 60-day freeze on discretionary spending such as shopping, dining out, and entertainment. Estimate the impact on savings, liquidity, and runway, and tell me whether the result would be meaningful or mostly symbolic.'
      ),
    },
    {
      id: 'current-spending-pressure-points',
      title: 'Where is spending most likely to sting me if I don’t watch it?',
      nodes: 2,
      prompt: buildPrompt(
        'Identify my current spending pressure points. Look at the most recent month-to-date behavior and recent rolling averages, then tell me which categories are most likely to cause regret or budget failure if I do nothing.'
      ),
    },
    {
      id: 'income-drop-twenty-percent',
      title: 'If income fell 20%, what would break first in my plan?',
      nodes: 3,
      prompt: buildPrompt(
        'Stress test my finances for a 20% income drop. Show what breaks first, how quickly my runway changes, which categories become unsustainable, and what defensive actions I should take in order of priority.'
      ),
    },
  ],
  [
    {
      id: 'month-end-forecast',
      title: 'Based on pace so far, where is this month probably going to land?',
      nodes: 2,
      prompt: buildPrompt(
        'Based on my current month-to-date pace, forecast where this month is likely to end for total expenses, savings, and major categories. Highlight the largest likely variance from plan and what I can still influence before the month closes.'
      ),
    },
    {
      id: 'spending-clusters',
      title: 'When do my bigger spends tend to pile up—is there a pattern?',
      nodes: 2,
      prompt: buildPrompt(
        'Find when my biggest spending clusters happen. Analyze whether my large expenses bunch around salary days, weekends, travel windows, or specific merchants, and tell me what pattern matters most for planning.'
      ),
    },
    {
      id: 'next-forty-five-day-safety',
      title: 'Do I look okay financially over the next month and a half?',
      nodes: 3,
      prompt: buildPrompt(
        'Assess my financial safety over the next 45 days. Use known recurring charges, recent transaction cadence, and current balances to tell me whether cash coverage looks comfortable, tight, or risky, and what I should do preemptively if needed.'
      ),
    },
  ],
  [
    {
      id: 'account-anomaly-scan',
      title: 'Any accounts showing behavior that doesn’t match how I use them?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan my accounts for anomalous activity or balance behavior. Flag unusual inflow/outflow swings, dormant accounts that suddenly matter, or accounts behaving differently than their intended purpose, and explain what deserves review first.'
      ),
    },
    {
      id: 'avoidable-expenses-last-quarter',
      title: 'Looking back at last quarter, what did I spend that I honestly could’ve skipped?',
      nodes: 2,
      prompt: buildPrompt(
        'Look back over the last quarter and identify the most avoidable expenses. Rank them by total impact, tell me which were one-off mistakes versus repeatable leaks, and give me the cleanest opportunities to reduce spending without hurting quality of life.'
      ),
    },
    {
      id: 'build-safety-buffer-faster',
      title: 'What’s the fastest realistic way to thicken my safety buffer?',
      nodes: 3,
      prompt: buildPrompt(
        'Show me how to build a stronger safety buffer faster using my current cash flow. Quantify how long it would take to add 1, 3, and 6 months of extra coverage under different cut or savings scenarios, and recommend the most realistic path.'
      ),
    },
  ],
  [
    {
      id: 'quarterly-money-brief',
      title: 'Walk me through a straight-talk quarterly brief on my money.',
      nodes: 2,
      prompt: buildPrompt(
        'Give me a quarterly executive brief on my finances. Summarize cash flow, savings rate, expense trend, account health, and any meaningful changes in portfolio or risk posture, as if you were briefing a disciplined operator on financial control.'
      ),
    },
    {
      id: 'budget-reset-recommendations',
      title: 'Which budgets need retuning to match how I actually spend?',
      nodes: 2,
      prompt: buildPrompt(
        'Review my recent spending behavior and tell me which budgets should be reset upward, downward, or restructured entirely. Separate unrealistic budgets from discipline problems so the plan becomes more useful rather than more permissive.'
      ),
    },
    {
      id: 'highest-leverage-move-this-month',
      title: 'What’s the single highest-impact money move I should make this month?',
      nodes: 1,
      prompt: buildPrompt(
        'Looking across my accounts, spending, runway, budgets, subscriptions, and portfolio, tell me the single highest-leverage financial move I should make this month. Justify it with actual numbers and explain why it beats the next two alternatives.'
      ),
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
