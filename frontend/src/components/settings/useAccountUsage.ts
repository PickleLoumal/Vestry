import { useUserAuth } from '@/contexts/UserAuthContext'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { customFetch } from '@/shared/api'
import type { AiUsageTokenTotals } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'

/** The shell owns this read, so menu presence never controls its cache or refresh. */
export function useAccountUsage() {
  const { me } = useUserAuth()
  const timezone = me?.timezone?.trim()
  // No request is enabled until the authenticated actor's timezone is available.
  const today = useLocalDateKey(timezone || 'UTC')
  const start = `${today.slice(0, 7)}-01`
  return useQuery({
    queryKey: ['ai-usage', 'tokens', me?.id, start, today, timezone],
    enabled: Boolean(me?.authenticated && me.id && timezone),
    queryFn: ({ signal }) =>
      customFetch<AiUsageTokenTotals>(
        `/ai/usage/tokens?start_date=${start}&end_date=${today}`,
        {},
        signal
      ),
    staleTime: 60_000,
    refetchInterval: 60_000,
  })
}
