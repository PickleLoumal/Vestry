import type { ChatMessage } from '@/pages/ChatPage/types'
import { customFetch } from '@/shared/api'
import { queryOptions } from '@tanstack/react-query'
import type { SessionInfo } from './sessionListQuery'

export interface SessionMessagePreview {
  text: string
}

export function sessionMessagePreview(rows: Record<string, unknown>[]): SessionMessagePreview | null {
  const last = rows.at(-1)
  return typeof last?.preview_text === 'string' ? { text: last.preview_text } : null
}

export function residentSessionPreview(messages: readonly ChatMessage[]): SessionMessagePreview | null {
  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index]
    if (message.role === 'system') continue
    if (message.role === 'user') return null
    return message.document && message.attribution
      ? { text: message.document.plain_text.slice(0, 600) } : null
  }
  return null
}

export function sessionPreviewQueryOptions(actorId: string | null, apiBaseUrl: string, session: SessionInfo) {
  return queryOptions({
    queryKey: ['chat-session-navigation-preview', apiBaseUrl, actorId, session.id, session.displayAt] as const,
    // Intent was already confirmed before mount. Let this bounded read finish
    // into Query's cache when the hover closes; consuming Query's signal here
    // would discard it and restart the same work on every return.
    queryFn: async () => sessionMessagePreview(await customFetch<Record<string, unknown>[]>(
      `/agents/sessions/${encodeURIComponent(session.id)}/history?preview=true`, {}, AbortSignal.timeout(10_000)
    )),
    enabled: actorId !== null,
    staleTime: 30_000,
    gcTime: 5 * 60_000,
    retry: false,
    networkMode: 'always',
    refetchOnWindowFocus: false,
  })
}
