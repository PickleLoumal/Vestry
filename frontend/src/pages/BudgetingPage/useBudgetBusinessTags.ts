import { useQuery } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'

import type { BusinessTagsPayload } from '@/shared/businessTags'

export type { BusinessTagCount, BusinessTagsPayload } from '@/shared/businessTags'

export function useBudgetBusinessTags() {
  return useQuery({
    queryKey: ['transactions', 'business-tags'],
    queryFn: ({ signal }) =>
      customFetch<BusinessTagsPayload>('/transactions/business-tags', { method: 'GET' }, signal),
    staleTime: 60_000,
  })
}
