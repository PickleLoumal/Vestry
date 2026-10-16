import { customFetch } from '@/shared/api'
import type { SessionSummary } from '@/shared/api/generated/model'
import { getApiBaseUrl } from '@/shared/api/runtime'
import { queryOptions } from '@tanstack/react-query'

export function archivedSessionPendingDeletesKey(
  actorId: string | null,
  apiBaseUrl = getApiBaseUrl()
) {
  return ['archived-chat-pending-deletes', apiBaseUrl, actorId] as const
}

export function archivedSessionListQueryOptions(
  actorId: string | null,
  apiBaseUrl = getApiBaseUrl()
) {
  return queryOptions({
    queryKey: ['chat-session-list', apiBaseUrl, actorId, { archived: true, limit: 2000 }] as const,
    queryFn: async ({ signal, client }) => {
      const rows = await customFetch<SessionSummary[]>(
        '/agents/sessions?limit=2000&archived=true',
        {},
        signal
      )
      // A delete is undoable for the toast's lifetime. Refetches during that
      // window must not resurrect a row before the DELETE has been committed.
      const pending =
        client.getQueryData<string[]>(archivedSessionPendingDeletesKey(actorId, apiBaseUrl)) ?? []
      return rows.filter((row) => !pending.includes(row.session_id))
    },
    enabled: actorId !== null,
    staleTime: 30_000,
    gcTime: 10 * 60_000,
    retry: false,
  })
}
