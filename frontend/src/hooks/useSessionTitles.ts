import { customFetch } from '@/shared/api/fetcher'
import type { SessionTitleLookupResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'

/** Source links and activity rows resolve names through the existing batch endpoint. */
export function useSessionTitles(sessionIds: string[]) {
  const ids = [...new Set(sessionIds)].sort()
  return useQuery({
    queryKey: ['session-titles', ids],
    enabled: ids.length > 0,
    queryFn: ({ signal }) =>
      customFetch<SessionTitleLookupResponse>('/agents/session-titles', {
        method: 'POST',
        body: { session_ids: ids },
        signal,
      }),
    staleTime: 60_000,
  })
}
