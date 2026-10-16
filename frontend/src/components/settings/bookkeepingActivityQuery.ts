import { customFetch } from '@/shared/api'
import type { BookkeepingActivityResponse } from '@/shared/api/generated/model'
import { queryOptions } from '@tanstack/react-query'

export function bookkeepingActivityQueryOptions(timezone: string) {
  return queryOptions({
    queryKey: ['transactions', 'bookkeeping-activity', timezone],
    queryFn: () => customFetch<BookkeepingActivityResponse>('/transactions/activity'),
  })
}
