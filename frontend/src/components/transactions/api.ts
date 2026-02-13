/**
 * Transaction API hooks.
 * 
 * These are temporary hooks until Orval generates them.
 * After running `npm run codegen`, these can be replaced with generated hooks.
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { customFetch } from '@/shared/api/fetcher'
import type {
  TransactionType,
  TransactionListResponse,
  AccountsForTypeResponse,
  TransactionCreateRequest,
  TransactionCreateResponse,
  TransactionDeleteResponse,
  TransactionParseResponse,
} from './types'
import type { QuantReport } from '@/shared/api/types'

// Query keys for cache invalidation
export const transactionKeys = {
  all: ['transactions'] as const,
  list: (params: {
    page?: number
    limit?: number
    startDate?: string
    endDate?: string
    ledgerId?: string | null
  }) => [...transactionKeys.all, 'list', params] as const,
  accounts: (type: TransactionType) => ['accounts', 'forType', type] as const,
}

export const quantKeys = {
  deepscan: (months: number, ledgerId?: string | null) =>
    ['quant', 'deepscan', months, ledgerId ?? 'all'] as const,
}

/**
 * Fetch transactions with pagination and optional date/ledger filtering.
 */
export function useTransactionsList(params: {
  page?: number
  limit?: number
  startDate?: string
  endDate?: string
  ledgerId?: string | null
} = {}) {
  // Backend max limit is 500 (higher for date-filtered monthly views)
  const { page = 1, limit = 50, startDate, endDate, ledgerId } = params

  return useQuery({
    queryKey: transactionKeys.list(params),
    queryFn: async () => {
      const searchParams = new URLSearchParams({
        page: String(page),
        limit: String(Math.min(limit, 500)), // Respect backend max
      })
      if (startDate) searchParams.set('start_date', startDate)
      if (endDate) searchParams.set('end_date', endDate)
      if (ledgerId) searchParams.set('ledger_id', ledgerId)

      return customFetch<TransactionListResponse>(
        `/transactions/list?${searchParams.toString()}`,
        { method: 'GET' }
      )
    },
    staleTime: 30_000, // 30 seconds
  })
}

/**
 * Fetch Quant deepscan data (SSOT for summary stats).
 * Uses the already computed cash_flow data from the backend.
 * When ledgerId is provided (and not 'all'), metrics are scoped to that ledger.
 */
export function useQuantDeepscan(
  cashFlowMonths: number = 12,
  ledgerId?: string | null
) {
  return useQuery({
    queryKey: quantKeys.deepscan(cashFlowMonths, ledgerId),
    queryFn: async () => {
      return customFetch<QuantReport>(
        '/quant/deepscan',
        {
          method: 'POST',
          body: {
            limit: 500,
            max_pages: 10,
            cash_flow_months: cashFlowMonths,
            shock_income_drop_pct: 0.2,
            shock_expense_increase_pct: 0.15,
            ledger_id: ledgerId && ledgerId !== 'all' ? ledgerId : null,
          },
        }
      )
    },
    staleTime: 5 * 60_000, // 5 minutes - this data doesn't change often
  })
}

/**
 * Fetch accounts suitable for a transaction type.
 */
export function useAccountsForType(type: TransactionType) {
  return useQuery({
    queryKey: transactionKeys.accounts(type),
    queryFn: async () => {
      return customFetch<AccountsForTypeResponse>(
        `/transactions/accounts/for-type?transaction_type=${type}`,
        { method: 'GET' }
      )
    },
    staleTime: 5 * 60_000, // 5 minutes (accounts don't change often)
  })
}

/**
 * Create a new transaction.
 */
export function useCreateTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({
      ledgerId,
      ...request
    }: TransactionCreateRequest & { ledgerId?: string | null }) => {
      const url = ledgerId
        ? `/transactions?ledger_id=${encodeURIComponent(ledgerId)}`
        : '/transactions'
      return customFetch<TransactionCreateResponse>(url, {
        method: 'POST',
        body: request,
      })
    },
    onSuccess: () => {
      // Invalidate transactions list to refetch
      queryClient.invalidateQueries({ queryKey: transactionKeys.all })
      // Also invalidate quant data since totals changed
      queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}

/**
 * Update an existing transaction.
 */
export function useUpdateTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({
      id,
      ledgerId,
      ...request
    }: Partial<TransactionCreateRequest> & { id: string; ledgerId?: string | null }) => {
      const url = ledgerId
        ? `/transactions/${id}?ledger_id=${encodeURIComponent(ledgerId)}`
        : `/transactions/${id}`
      return customFetch<TransactionCreateResponse>(url, {
        method: 'PUT',
        body: request,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: transactionKeys.all })
      queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}

/**
 * Parse natural language into structured transaction data.
 */
export function useParseTransaction() {
  return useMutation({
    mutationFn: async (params: { text: string; ledgerId?: string | null }) => {
      const searchParams = new URLSearchParams()
      if (params.ledgerId && params.ledgerId !== 'all') {
        searchParams.set('ledger_id', params.ledgerId)
      }
      const url = searchParams.toString()
        ? `/transactions/parse?${searchParams.toString()}`
        : '/transactions/parse'
      return customFetch<TransactionParseResponse>(url, {
        method: 'POST',
        body: { text: params.text },
      })
    },
  })
}

/**
 * Delete a transaction.
 */
export function useDeleteTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (id: string) => {
      return customFetch<TransactionDeleteResponse>(
        `/transactions/${id}`,
        { method: 'DELETE' }
      )
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: transactionKeys.all })
      queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}
