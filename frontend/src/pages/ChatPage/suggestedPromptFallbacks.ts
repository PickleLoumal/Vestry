import type { ChatSuggestion } from '@/shared/api/generated/model'

// Availability fallback only. These questions make no claims about personal
// facts and never replace the background generator or its ranked results.
export const FALLBACK_SUGGESTED_PROMPTS: ChatSuggestion[] = [
  {
    id: 'fallback:spending',
    title: 'Which spending changes would make the biggest difference?',
    prompt:
      'Compare my recurring commitments and flexible spending. Show which changes would free up meaningful money for my priorities and what I would give up with each option.',
  },
  {
    id: 'fallback:upcoming',
    title: 'How much cash should I keep available?',
    prompt:
      'Use my balances, upcoming payments and regular living costs to work out how much cash to keep accessible over the next month, and how much could go toward my goals.',
  },
  {
    id: 'fallback:goals',
    title: 'What monthly plan would get me to my goal?',
    prompt:
      'Take my current financial goal and work out the monthly contribution needed to reach it. Compare that with my cash flow and show how changing the contribution, deadline or target would affect the plan. Start by clarifying the goal if I have not chosen one yet.',
  },
  {
    id: 'fallback:explore',
    title: 'What can I explore with Vestry?',
    prompt:
      'Help me choose a useful first question based on my interests and the information I have added to Vestry. Show what answering it would help me understand or decide.',
  },
  {
    id: 'fallback:financial-picture',
    title: 'What deserves attention in my finances first?',
    prompt:
      'Review my assets, debts, cash flow and goals together. Identify the most consequential decision for me now, compare the practical alternatives, and explain how each would affect my financial flexibility.',
  },
]
