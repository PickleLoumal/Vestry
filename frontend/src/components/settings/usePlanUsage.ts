import { usageMonthBounds } from '@/components/settings/planUsagePresentation'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api'
import type { AiUsageResponse } from '@/shared/api/generated/model'
import { keepPreviousData, queryOptions, useQuery } from '@tanstack/react-query'

export function planUsageQueryOptions(
  userId: string | undefined,
  month: string,
  today: string,
  timezone: string
) {
  const bounds = usageMonthBounds(month, today)
  return queryOptions({
    queryKey: ['ai-usage', 'plan', userId, bounds.start, bounds.end, timezone],
    enabled: Boolean(userId),
    queryFn: async ({ signal }) => ({
      month,
      response: await customFetch<AiUsageResponse>(
        `/ai/usage?start_date=${bounds.start}&end_date=${bounds.end}&page_size=25`,
        {},
        signal
      ),
    }),
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === userId ? keepPreviousData(previous) : undefined,
    staleTime: 30_000,
    refetchInterval: 60_000,
  })
}

export function usePlanUsage(month: string, today: string, timezone: string) {
  const { me } = useUserAuth()
  return useQuery(planUsageQueryOptions(me?.id, month, today, timezone))
}
