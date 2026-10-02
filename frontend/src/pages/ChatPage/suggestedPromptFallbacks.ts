import type { ChatSuggestion } from '@/shared/api/generated/model'

// Availability fallback only. These questions make no claims about personal
// facts and never replace the background generator or its ranked results.
export const FALLBACK_SUGGESTED_PROMPTS: ChatSuggestion[] = [
  {
    id: 'fallback:spending',
    title: 'Help me understand my recent spending',
    prompt:
      'Review the spending data I have available in Vestry. Explain the main patterns and changes, with the relevant dates and categories. Distinguish recurring costs from one-off purchases, and make clear where the available history is too limited to draw a conclusion.',
  },
  {
    id: 'fallback:upcoming',
    title: 'What should I plan for next?',
    prompt:
      'Look at my available balances, upcoming bills, subscriptions and commitments. Help me understand what I should plan for over the next month. Use only recorded obligations and clearly distinguish estimates from confirmed amounts.',
  },
  {
    id: 'fallback:goals',
    title: 'Help me think through a financial goal',
    prompt:
      'Help me think through a financial goal. If I already have an active goal or an unfinished plan in our recent conversations, use that context. Otherwise, help me clarify what I want to achieve before proposing a plan. Do not assume a savings target or lifestyle change for me.',
  },
  {
    id: 'fallback:explore',
    title: 'What can I explore with Vestry?',
    prompt:
      'Based on the data and features currently available to me, suggest useful things I can do with Vestry. Explain what each would help me understand or decide. If I have not added financial data yet, help me choose where to start.',
  },
  {
    id: 'fallback:financial-picture',
    title: 'How is my overall financial picture changing?',
    prompt:
      'Help me understand my overall financial picture using the accounts and history available in Vestry. Explain how assets, debts and cash flow relate, using consistent currencies and time periods. Tell me what is missing before drawing conclusions about trends.',
  },
]
