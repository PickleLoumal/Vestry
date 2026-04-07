/**
 * Hook for fetching business tags from the DB.
 * Shares the same query key as BudgetingPage/useBudgetBusinessTags so both
 * surfaces benefit from the same cache entry.
 */

import { useQuery } from '@tanstack/react-query'

import { customFetch } from '@/shared/api/fetcher'

import type { BusinessTagsPayload } from '@/shared/businessTags'

export type { BusinessTagCount, BusinessTagsPayload } from '@/shared/businessTags'
export {
  BUSINESS_TAG_FALLBACK,
  mergeFormTagsForUpdate,
  resolveBusinessTagOptions,
  resolveFormTagFromTags,
} from '@/shared/businessTags'

export function useTransactionBusinessTags() {
  return useQuery({
    queryKey: ['transactions', 'business-tags'],
    queryFn: ({ signal }) =>
      customFetch<BusinessTagsPayload>('/transactions/business-tags', { method: 'GET' }, signal),
    staleTime: 60_000,
  })
}
