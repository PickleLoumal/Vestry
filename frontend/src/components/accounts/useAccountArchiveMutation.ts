import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { customFetch } from '@/shared/api/fetcher'
import { getGetAccountAccountsAccountIdGetQueryKey } from '@/shared/api/generated/endpoints/accounts/accounts'
import type { AccountArchiveResponse } from '@/shared/api/generated/model/accountArchiveResponse'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ACCOUNT_ARCHIVE_MUTATION_KEY,
  accountArchiveStateKey,
  type AccountArchiveChange,
  publishAccountArchive,
} from './AccountArchiveState'

export function useAccountArchiveMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationKey: ACCOUNT_ARCHIVE_MUTATION_KEY,
    mutationFn: ({ id, archived }: AccountArchiveChange) =>
      customFetch<AccountArchiveResponse>(`/accounts/${id}/${archived ? 'archive' : 'restore'}`, {
        method: 'POST',
      }),
    onMutate: ({ id }) =>
      Promise.all([
        queryClient.cancelQueries({ queryKey: ['/accounts/'] }),
        queryClient.cancelQueries({ queryKey: accountArchiveStateKey }),
        queryClient.cancelQueries({ queryKey: getGetAccountAccountsAccountIdGetQueryKey(id) }),
      ]),
    onSuccess: (response) => {
      publishAccountArchive(queryClient, response.account)
      return invalidateLedgerDerivedQueries(queryClient)
    },
  })
}
