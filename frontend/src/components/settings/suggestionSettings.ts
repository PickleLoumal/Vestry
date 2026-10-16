import { customFetch } from '@/shared/api'
import type { SuggestionSettings } from '@/shared/api/generated/model'
import { queryOptions } from '@tanstack/react-query'

export function suggestionSettingsQueryOptions(userId: string | null) {
  return queryOptions({
    queryKey: ['chat-suggestions', 'settings', userId],
    queryFn: () => customFetch<Required<SuggestionSettings>>('/chat-suggestions/settings'),
    enabled: Boolean(userId),
  })
}

export function suggestionSettingsDraft(data: Required<SuggestionSettings>) {
  const prompt = data.prompt
    .replace(/\r\n?/g, '\n')
    .split(/(\n[\t ]*\n)/)
    .map((part, index) => (index % 2 === 0 ? part.replace(/[\t ]*\n[\t ]*/g, ' ') : part))
    .join('')
  return { ...data, prompt }
}
