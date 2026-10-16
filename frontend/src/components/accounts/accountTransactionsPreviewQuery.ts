import { accountTransactionMoney } from './accountTransactionMoney'
import { transactionsListQueryOptions } from '@/components/transactions/api'
import type { TransactionListResponse, TransactionResponse } from '@/components/transactions/types'
import type { QueryClient } from '@tanstack/react-query'

export function accountRecentTransactionsQueryOptions(client: QueryClient, accountId: string) {
  const options = transactionsListQueryOptions({ accountId, page: 1, limit: 5 })
  // Only reuse a complete first page for this account, never a filtered subset or another account.
  const resident = client
    .getQueryCache()
    .findAll({ queryKey: ['transactions', 'list'] })
    .filter((query) => {
      const params = query.queryKey[2] as Record<string, unknown> | undefined
      const data = query.state.data as TransactionListResponse | undefined
      return (
        query.queryKey.length === 3 &&
        params?.accountId === accountId &&
        (params.page === undefined || params.page === 1) &&
        !query.state.isInvalidated &&
        [
          'subscriptionId',
          'startDate',
          'endDate',
          'tag',
          'rootCategoryId',
          'categoryId',
          'tagOperator',
          'categoryOperator',
        ].every((key) => params[key] === undefined) &&
        data?.page === 1 &&
        Array.isArray(data.transactions) &&
        (data.transactions.length >= 5 || data.transactions.length === data.total)
      )
    })
    .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt)[0]
  const data = resident?.state.data as TransactionListResponse | undefined
  return {
    ...options,
    initialData: data
      ? { ...data, limit: 5, transactions: data.transactions.slice(0, 5) }
      : undefined,
    initialDataUpdatedAt: resident?.state.dataUpdatedAt,
    gcTime: 5 * 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  }
}

export function accountPreviewAmount(transaction: TransactionResponse, accountId: string) {
  const incoming =
    transaction.type === 'transfer'
      ? transaction.destination_account_id === accountId
      : transaction.type === 'income'
  return { ...accountTransactionMoney(transaction, accountId), incoming }
}
