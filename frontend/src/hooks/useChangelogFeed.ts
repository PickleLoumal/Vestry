import bootstrap from 'virtual:changelog-bootstrap'
import {
  CHANGELOG_FEED_URL,
  CHANGELOG_STALE_TIME,
  fetchRecentChangelog,
  readChangelogCache,
  retryChangelog,
} from '@/lib/changelogFeed'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

export function useChangelogFeed() {
  const [cached] = useState(() => readChangelogCache() ?? bootstrap)
  return useQuery({
    queryKey: ['changelog', CHANGELOG_FEED_URL],
    queryFn: ({ signal }) => fetchRecentChangelog(signal),
    initialData: cached,
    initialDataUpdatedAt: cached.fetchedAt,
    staleTime: CHANGELOG_STALE_TIME,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
    refetchInterval: 5 * 60_000,
    retry: retryChangelog,
  })
}
