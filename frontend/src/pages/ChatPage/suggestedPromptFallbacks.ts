import type { ChatSuggestion } from '@/shared/api/generated/model'

// First-use examples only; never replace an intentionally empty personalized batch.
export const FALLBACK_SUGGESTED_PROMPTS: ChatSuggestion[] = [
  ['spending', 'How has my spending changed recently?'],
  ['upcoming', 'What payments do I have coming up?'],
  ['explore', 'What can I explore with Vestry?'],
].map(([id, question]) => ({ id: `fallback:${id}`, title: question, prompt: question }))
