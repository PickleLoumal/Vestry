import { customFetch } from '@/shared/api'
import type { AiUsageResponse } from '@/shared/api/generated/model'
import { keepPreviousData, queryOptions } from '@tanstack/react-query'

export function aiUsageQueryOptions(
  userId: string | undefined,
  timezone: string,
  startDate: string | undefined,
  endDate: string | undefined,
  page: number,
  pageSize: number
) {
  return queryOptions({
    queryKey: ['ai-usage', 'analytics', userId, timezone, startDate, endDate, page, pageSize],
    enabled: Boolean(userId && startDate && endDate),
    queryFn: ({ signal }) => {
      if (!startDate || !endDate) throw new Error('Usage requires both date bounds')
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
        page: String(page),
        page_size: String(pageSize),
      })
      return customFetch<AiUsageResponse>(`/ai/usage?${params}`, {}, signal)
    },
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === userId ? keepPreviousData(previous) : undefined,
    staleTime: 60_000,
  })
}
