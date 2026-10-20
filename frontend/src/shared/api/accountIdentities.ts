import { queryOptions, useQuery } from '@tanstack/react-query'
import { readAccountIdentitiesAccountsIdentitiesGet } from './generated/endpoints/accounts/accounts'

export const accountIdentitiesQueryOptions = () =>
  queryOptions({
    queryKey: ['/accounts/identities'] as const,
    queryFn: ({ signal }) => readAccountIdentitiesAccountsIdentitiesGet({ signal }),
    staleTime: 5 * 60_000,
  })

export function useAccountIdentities() {
  return useQuery(accountIdentitiesQueryOptions())
}
