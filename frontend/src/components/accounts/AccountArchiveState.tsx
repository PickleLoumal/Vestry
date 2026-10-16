import type { AccountResponse } from '@/shared/api'
import {
  getGetAccountAccountsAccountIdGetQueryKey,
  getListAccountsAccountsGetQueryKey,
  useListAccountsAccountsGet,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import type { AccountListResponse } from '@/shared/api/generated/model/accountListResponse'
import { type QueryClient, useMutationState } from '@tanstack/react-query'
import { createContext, type ReactNode, useContext, useMemo } from 'react'

export const ACCOUNT_ARCHIVE_MUTATION_KEY = ['accounts', 'archive'] as const
export type AccountArchiveChange = { id: string; archived: boolean }
const archivedAccountsKey = getListAccountsAccountsGetQueryKey({
  archived: true,
})
const ArchiveStateContext = createContext<{
  archived: ReadonlyMap<string, boolean>
  loaded: boolean
} | null>(null)

/** One canonical query for every card, including historical mentions with only an ID. */
export function AccountArchiveStateProvider({ children }: { children: ReactNode }) {
  const { data } = useListAccountsAccountsGet(
    { archived: true },
    { query: { staleTime: 5 * 60_000 } }
  )
  const pending = useMutationState({
    filters: { mutationKey: ACCOUNT_ARCHIVE_MUTATION_KEY, status: 'pending' },
    select: (mutation) => mutation.state.variables as AccountArchiveChange,
  })
  const state = useMemo(() => {
    if (!data && pending.length === 0) return null
    const result = new Map<string, boolean>(data?.data.map((account) => [account.id, true]))
    for (const change of pending) result.set(change.id, change.archived)
    return { archived: result, loaded: Boolean(data) }
  }, [data, pending])
  return <ArchiveStateContext.Provider value={state}>{children}</ArchiveStateContext.Provider>
}

export function useAccountArchived(account: {
  id: string
  archived_at?: string | null
}) {
  const state = useContext(ArchiveStateContext)
  return state?.archived.get(account.id) ?? (state?.loaded ? false : Boolean(account.archived_at))
}

/** Publish the server response before refetching lists, so archive/restore cannot blink. */
export function publishAccountArchive(queryClient: QueryClient, account: AccountResponse) {
  queryClient.setQueryData(getGetAccountAccountsAccountIdGetQueryKey(account.id), account)
  queryClient.setQueryData<AccountListResponse>(archivedAccountsKey, (previous) => {
    if (!previous) return previous
    const data = previous.data.filter((item) => item.id !== account.id)
    if (account.archived_at) data.push(account)
    return { ...previous, data, count: data.length }
  })
}
