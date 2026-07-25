import type { AccountPreviewResponse } from '@/shared/api'
import { customFetch } from '@/shared/api/fetcher'
import { useQuery } from '@tanstack/react-query'

export const accountPreviewQueryKey = (accountId: string) =>
  ['accounts', accountId, 'preview'] as const

export async function fetchAccountPreview(accountId: string): Promise<AccountPreviewResponse> {
  return customFetch<AccountPreviewResponse>(`/accounts/${encodeURIComponent(accountId)}/preview`, {
    method: 'GET',
  })
}

export function useAccountPreview(accountId: string, enabled: boolean) {
  return useQuery({
    queryKey: accountPreviewQueryKey(accountId),
    queryFn: () => fetchAccountPreview(accountId),
    enabled,
    staleTime: 30_000,
  })
}
