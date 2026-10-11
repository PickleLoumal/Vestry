import { useUserAuth } from '@/contexts/UserAuthContext'
import { usageMonthBounds } from '@/components/settings/planUsagePresentation'
import { customFetch } from '@/shared/api'
import type { AiUsageResponse } from '@/shared/api/generated/model'
import { keepPreviousData, useQuery } from '@tanstack/react-query'

export function usePlanUsage(month: string, today: string, timezone: string) {
  const { me } = useUserAuth()
  const bounds = usageMonthBounds(month, today)
  return useQuery({
    queryKey: ['ai-usage', 'plan', me?.id, bounds.start, bounds.end, timezone],
    enabled: Boolean(me?.id),
    queryFn: async () => ({
      month,
      response: await customFetch<AiUsageResponse>(
        `/ai/usage?start_date=${bounds.start}&end_date=${bounds.end}&page_size=25`
      ),
    }),
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === me?.id ? keepPreviousData(previous) : undefined,
    staleTime: 30_000,
    refetchInterval: 60_000,
  })
}
