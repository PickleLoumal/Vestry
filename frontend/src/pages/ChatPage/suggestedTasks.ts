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
  'Look at my actual Vestry data (accounts, transactions, budgets, subscriptions, portfolio). Give me a direct, realistic analysis of this. Keep it concise: start with a clear verdict and the key numbers, break down what is driving it, point out any risks or things that look off, and give me 2 or 3 specific next steps. If any data is missing, just let me know but give me the best analysis you can with what is there.'

const buildPrompt = (body: string): string => `${ANALYST_PROMPT_PREFIX}\n\n${body}`

export const SUGGESTED_TASK_GROUPS: readonly SuggestedTaskGroup[] = [
  [
    {
      id: 'tokyo-trip-liquidity',
      title: 'Can I actually afford a HK$30,000 Tokyo trip next month?',
      nodes: 3,
      prompt: buildPrompt(
        'Let\'s see if I can realistically spend HK$30,000 on a Tokyo trip next month. Check my cash, credit card balances, and recent spending. How would this affect my cash flow, liquid runway, and buffers? Let me know if it\'s safe, what I\'d need to cut back on to make it work, and what happens if the month after is tight.'
      ),
    },
    {
      id: 'account-health-review',
      title: 'Are any of my accounts acting weird or poorly managed?',
      nodes: 2,
      prompt: buildPrompt(
        'Take a look at all of my active accounts. Check their balances, recent inflows and outflows, and any idle cash. Tell me if any are overfunded, underfunded, or not being used the way they should be, and give me 2 or 3 quick moves to clean them up.'
      ),
    },
    {
      id: 'last-month-expense-breakdown',
      title: 'Where did my money actually go last month?',
      nodes: 2,
      prompt: buildPrompt(
        'I want to see a realistic breakdown of last month\'s expenses. Show me where the biggest chunks went, rank the top categories, and compare it to the month before. Help me separate the structural, everyday expenses from any one-off spikes.'
      ),
    },
  ],
  [
    {
      id: 'burn-rate-runway-now',
      title: 'How long is my runway if my income stopped today?',
      nodes: 3,
      prompt: buildPrompt(
        'What\'s my real burn rate and runway right now based on my cash and liquid assets? Show me my immediate cash runway versus total liquid runway, tell me what\'s driving the burn, and let me know if my situation is getting better, worse, or staying steady.'
      ),
    },
    {
      id: 'abnormal-expenses-this-month',
      title: 'Did I buy anything unusual or suspicious this month?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan my spending this month for anything that looks out of the ordinary. Compare recent merchants, categories, and transaction sizes against my normal habits. Let me know if anything stands out as weird, seasonal, or a potential spending leak.'
      ),
    },
    {
      id: 'portfolio-weekly-check',
      title: 'How did my investments do this week?',
      nodes: 1,
      prompt: buildPrompt(
        'Give me a simple, direct read on my portfolio\'s performance this week. What were the main drivers, did my asset mix change much, and is there anything I should rebalance or keep a close eye on?'
      ),
    },
  ],
  [
    {
      id: 'savings-rate-thirty',
      title: 'How do I actually get to a 30% savings rate?',
      nodes: 3,
      prompt: buildPrompt(
        'Look at my current savings rate and show me what it would take to hit 30% without resorting to impossible lifestyle changes. Where are the highest-leverage spots to cut back or shift funds, and how wide is the gap right now?'
      ),
    },
    {
      id: 'spending-trend-twelve-months',
      title: 'How has my spending changed over the past year?',
      nodes: 2,
      prompt: buildPrompt(
        'Look at my spending over the last year. Where are the biggest shifts month to month or quarter to quarter? Tell me which categories are creeping up structurally and what trends I should be most concerned about.'
      ),
    },
    {
      id: 'subscription-audit',
      title: 'Which subscriptions should I cancel right now?',
      nodes: 2,
      prompt: buildPrompt(
        'Go through my recurring subscriptions and memberships. How much do they cost me per year? Group them by what\'s actually necessary versus nice-to-have, flag any overlaps, and tell me where I can cut or downgrade for the easiest savings.'
      ),
    },
  ],
  [
    {
      id: 'apartment-upgrade-stress-test',
      title: 'Can I afford a place that costs HK$5,000 more in rent?',
      nodes: 3,
      prompt: buildPrompt(
        'What happens if my rent goes up by HK$5,000 a month? Run the numbers on how this affects my savings rate, monthly cash flow, liquid runway, and emergency safety. Give me a straight recommendation on whether this upgrade is worth the extra financial pressure.'
      ),
    },
    {
      id: 'emergency-buffer-adequacy',
      title: 'Is my emergency fund actually safe?',
      nodes: 2,
      prompt: buildPrompt(
        'Is my emergency fund actually solid enough for my lifestyle? Compare what I have in liquid reserves against 3, 6, and 12 months of my typical expenses. Tell me if I have any real gaps and how I should rebuild or rebalance things.'
      ),
    },
    {
      id: 'fastest-rising-categories',
      title: 'Where am I starting to overspend without noticing?',
      nodes: 2,
      prompt: buildPrompt(
        'Which of my spending categories are creeping up the fastest? Compare this month, last month, and my recent averages. Tell me which increases are just temporary noise and which ones look like a structural leak I need to plug.'
      ),
    },
  ],
  [
    {
      id: 'big-purchase-funding-plan',
      title: 'I want to buy something for HK$20,000. How should I pay for it?',
      nodes: 3,
      prompt: buildPrompt(
        'If I want to make a HK$20,000 discretionary purchase this month, what\'s the best way to fund it? Look at my accounts and tell me whether to use cash, credit cards, or pull from investments. Explain the trade-offs for my liquidity and portfolio.'
      ),
    },
    {
      id: 'idle-cash-analysis',
      title: 'Is too much of my cash sitting idle?',
      nodes: 2,
      prompt: buildPrompt(
        'How much of my cash is just sitting around doing nothing? Separate my emergency fund and operating cash from actual excess cash, and suggest where I can move the extra money to make it work harder without hurting my short-term safety.'
      ),
    },
    {
      id: 'fixed-vs-discretionary-split',
      title: 'How much of my monthly spending is actually optional?',
      nodes: 2,
      prompt: buildPrompt(
        'Break my typical spending down into fixed bills, semi-fixed costs, and purely discretionary items. Show me the percentage in each bucket so I can see how much flexibility I really have, and tell me where to cut first if I need to.'
      ),
    },
  ],
  [
    {
      id: 'budget-slippage-review',
      title: 'Which of my budgets am I about to blow past?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare what I\'ve spent so far this month against my active budgets. Which categories are on track to overshoot, which budgets are just unrealistic, and what quick adjustments should I make before the month ends?'
      ),
    },
    {
      id: 'merchant-spend-creep',
      title: 'Which merchants are slowly draining my money?',
      nodes: 2,
      prompt: buildPrompt(
        'Which specific merchants are driving my spending up over the last 90 days? Look for recurring small or medium purchases that add up, rank the biggest culprits, and tell me which ones I should cut off first.'
      ),
    },
    {
      id: 'cashflow-by-account',
      title: 'How does cash actually move between my accounts?',
      nodes: 2,
      prompt: buildPrompt(
        'Show me how cash flows in and out of each account so I can see where the money is moving. Tell me which accounts handle the heavy lifting, which ones are just creating noise, and whether my current setup is helping or hurting.'
      ),
    },
  ],
  [
    {
      id: 'annual-prepay-decision',
      title: 'Should I switch any subscriptions to annual prepay?',
      nodes: 2,
      prompt: buildPrompt(
        'Look at my active subscriptions and check if switching any from monthly to annual billing makes sense. Compare the savings and the payback period against the upfront cash cost, and only recommend it if the math is clearly in my favor.'
      ),
    },
    {
      id: 'lifestyle-creep-analysis',
      title: 'Am I spending more just because I\'m earning more?',
      nodes: 2,
      prompt: buildPrompt(
        'Compare how my income has grown against how my expenses have changed recently. Is lifestyle creep eating up my gains, and if so, in which categories? Let me know if my higher income is actually building my net worth.'
      ),
    },
    {
      id: 'travel-spending-habit',
      title: 'How much do I actually spend on travel in a year?',
      nodes: 2,
      prompt: buildPrompt(
        'Look at my travel-related spending over the last year. Is it just a few one-off trips or is it becoming a regular habit? Let me know the total cost and whether this is a reasonable expense or a structural drag on my savings.'
      ),
    },
  ],
  [
    {
      id: 'best-rebalance-move',
      title: 'If I rebalanced once, what\'s the most sensible move right now?',
      nodes: 2,
      prompt: buildPrompt(
        'Check my current investment mix and tell me the single most logical rebalancing move to make right now. Focus on concentration risk, liquidity, and whether my positioning is still safe and sensible.'
      ),
    },
    {
      id: 'rmb-to-hkd-conversion',
      title: 'Does it still make sense for me to convert RMB to HKD?',
      nodes: 2,
      prompt: buildPrompt(
        'Look at my cash currency mix and tell me if converting RMB to HKD makes sense right now. Base this on my actual liquid needs, asset allocation, and concentration risk rather than just general macro trends.'
      ),
    },
    {
      id: 'cash-allocation-plan',
      title: 'What\'s the smartest way to split my cash across accounts?',
      nodes: 3,
      prompt: buildPrompt(
        'If you were me, how would you divide my cash across checking, savings, term deposits, and investment accounts? Help me optimize for liquidity, yield, and safety, and show me what my target balances should look like.'
      ),
    },
  ],
  [
    {
      id: 'discretionary-freeze-sixty-days',
      title: 'What would my runway look like if I cut all fun spending for 60 days?',
      nodes: 3,
      prompt: buildPrompt(
        'What happens if I pause all non-essential spending (like shopping, eating out, and entertainment) for the next 60 days? Estimate how much extra cash I\'d save, the impact on my runway, and whether it\'s worth the effort.'
      ),
    },
    {
      id: 'current-spending-pressure-points',
      title: 'Where are my biggest budget warning signs right now?',
      nodes: 2,
      prompt: buildPrompt(
        'What are my main spending pressure points right now? Look at my recent day-to-day spending and rolling averages, and tell me which categories are most likely to blow my budget or cause regret if I don\'t pay attention.'
      ),
    },
    {
      id: 'income-drop-twenty-percent',
      title: 'What breaks first if my income drops by 20%?',
      nodes: 3,
      prompt: buildPrompt(
        'Let\'s stress test my finances for a 20% drop in income. What breaks first, how fast does my runway shrink, and which of my expenses would become unsustainable? Give me a prioritized checklist of defensive cuts.'
      ),
    },
  ],
  [
    {
      id: 'month-end-forecast',
      title: 'How much am I on track to spend by the end of this month?',
      nodes: 2,
      prompt: buildPrompt(
        'Based on my spending pace so far, where is this month going to land for total expenses, savings, and key categories? Tell me where the biggest overshoots are likely to be and what I can still change before the month ends.'
      ),
    },
    {
      id: 'spending-clusters',
      title: 'Do my big expenses always pile up around the same times?',
      nodes: 2,
      prompt: buildPrompt(
        'Look for patterns in when my largest expenses happen. Do they bunch up around payday, weekends, trips, or specific merchants? Tell me what this pattern means for how I should pace myself.'
      ),
    },
    {
      id: 'next-forty-five-day-safety',
      title: 'Will I be fine financially over the next 45 days?',
      nodes: 3,
      prompt: buildPrompt(
        'Check my near-term financial safety for the next month and a half. Based on upcoming bills, typical spending cadence, and current balances, let me know if my cash coverage is safe, tight, or risky, and if I need to make any preemptive adjustments.'
      ),
    },
  ],
  [
    {
      id: 'account-anomaly-scan',
      title: 'Are any of my bank accounts acting out of character?',
      nodes: 2,
      prompt: buildPrompt(
        'Scan my accounts for any weird activity or balance swings. Flag any unexpected inflows or outflows, dormant accounts that are suddenly active, or accounts behaving differently than their main purpose, and explain what I should look at first.'
      ),
    },
    {
      id: 'avoidable-expenses-last-quarter',
      title: 'What did I spend money on last quarter that I really should have skipped?',
      nodes: 2,
      prompt: buildPrompt(
        'Look back at last quarter\'s transactions and point out the most avoidable expenses. Rank them by cost, separate one-off splurges from recurring habits, and highlight the easiest ways to cut back without ruining my quality of life.'
      ),
    },
    {
      id: 'build-safety-buffer-faster',
      title: 'How can I beef up my emergency savings as fast as possible?',
      nodes: 3,
      prompt: buildPrompt(
        'What\'s the quickest, most realistic way to build a thicker cash safety buffer? Show me how long it would take to add 1, 3, and 6 months of extra coverage under a few different savings scenarios, and tell me which path makes the most sense.'
      ),
    },
  ],
  [
    {
      id: 'quarterly-money-brief',
      title: 'Can I get a no-nonsense quarterly recap of my finances?',
      nodes: 2,
      prompt: buildPrompt(
        'Give me a direct, realistic recap of how my finances did last quarter. Cover cash flow, savings rate, spending trends, account balances, and any portfolio changes. Speak to me like a business partner who needs a clear, honest overview of where we stand.'
      ),
    },
    {
      id: 'budget-reset-recommendations',
      title: 'Which of my budgets are completely out of touch with reality?',
      nodes: 2,
      prompt: buildPrompt(
        'Look at my actual spending and tell me which of my budgets are completely disconnected from how I live. Which ones should be raised, lowered, or scrapped? Separate budgets that are just too tight from areas where I actually need better discipline.'
      ),
    },
    {
      id: 'highest-leverage-move-this-month',
      title: 'What\'s the single most important money move I should make this month?',
      nodes: 1,
      prompt: buildPrompt(
        'Looking at my accounts, spending, runway, budgets, subscriptions, and portfolio, what is the single highest-impact move I should make this month? Back it up with my actual numbers and tell me why it beats the alternatives.'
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
