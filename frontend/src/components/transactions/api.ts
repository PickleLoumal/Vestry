/**
 * Canonical application-query adapters for ledger-derived screens.
 *
 * Orval owns transport and response types. This module owns stable cache keys,
 * normalized screen parameters, cross-surface invalidation, and read-style
 * caching for POST endpoints such as financial report.
 */

import { installmentKeys } from '@/components/installments/queryKeys'
import { subscriptionKeys } from '@/components/subscriptions/queryKeys'
import { customFetch } from '@/shared/api/fetcher'
import {
  getReadPaymentOccurrencesLedgersPaymentOccurrencesGetQueryKey,
  getReadUpcomingPaymentsLedgersUpcomingPaymentsGetQueryKey,
} from '@/shared/api/generated/endpoints/ledgers/ledgers'
import {
  financialCategoryMatrixFinancialCategoryMatrixGet,
  financialReportFinancialReportPost,
  overviewPeriodFinancialOverviewPeriodGet,
} from '@/shared/api/generated/endpoints/financial/financial'
import {
  getTransactionTransactionsTransactionIdGet,
  suggestTransactionDefaultsTransactionsSuggestDefaultsPost,
} from '@/shared/api/generated/endpoints/transactions/transactions'
import type { AllAccountsResponse, FinancialReportRequest } from '@/shared/api/generated/model'
import type { TransactionSummaryResponse } from '@/shared/api/generated/model/transactionSummaryResponse'
import {
  type QueryClient,
  type QueryFilters,
  infiniteQueryOptions,
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { toast } from 'sonner'
import { showTransactionDeletedToast } from './transactionDeletedToast'
import type {
  TransactionCategoryBreakdownResponse,
  TransactionCreateRequest,
  TransactionCreateResponse,
  TransactionDeleteResponse,
  TransactionListResponse,
  TransactionParseResponse,
  TransactionResponse,
  TransactionType,
} from './types'

type TransactionFilterParam = string | string[]
export type TransactionFilterOperator = 'any' | 'not'

/** Transaction details share the ledger cache owner and cancellation contract. */
export function useTransaction(transactionId: string | null | undefined) {
  const id = transactionId ?? ''
  return useQuery({
    queryKey: transactionKeys.detail(id),
    queryFn: ({ signal }) => getTransactionTransactionsTransactionIdGet(id, { signal }),
    enabled: Boolean(id),
    staleTime: 60_000,
  })
}

function appendRepeatedFilter(
  searchParams: URLSearchParams,
  key: string,
  value: TransactionFilterParam | undefined,
  { dropAll = false }: { dropAll?: boolean } = {}
): boolean {
  const values = Array.isArray(value) ? value : value == null ? [] : [value]
  const seen = new Set<string>()
  let appended = false
  for (const raw of values) {
    const normalized = raw.trim()
    if (!normalized || (dropAll && normalized.toLowerCase() === 'all') || seen.has(normalized)) {
      continue
    }
    seen.add(normalized)
    searchParams.append(key, normalized)
    appended = true
  }
  return appended
}

// Query keys for cache invalidation
export const transactionKeys = {
  all: ['transactions'] as const,
  detail: (id: string) => [...transactionKeys.all, 'detail', id] as const,
  list: (params: {
    subscriptionId?: string
    installmentId?: string
    accountId?: string
    page?: number
    limit?: number
    startDate?: string
    endDate?: string
    tag?: TransactionFilterParam
    rootCategoryId?: string
    categoryId?: TransactionFilterParam
    tagOperator?: TransactionFilterOperator
    categoryOperator?: TransactionFilterOperator
    includeDescendants?: boolean
  }) => [...transactionKeys.all, 'list', params] as const,
  summary: (params: {
    accountId?: string
    startDate?: string
    endDate?: string
    tag?: TransactionFilterParam
    categoryId?: TransactionFilterParam
    tagOperator?: TransactionFilterOperator
    categoryOperator?: TransactionFilterOperator
  }) => [...transactionKeys.all, 'summary', params] as const,
  categoryBreakdown: (params: {
    startDate?: string
    endDate?: string
    tag?: string
  }) => [...transactionKeys.all, 'categoryBreakdown', params] as const,
  accounts: ['accounts', 'transactionOptions'] as const,
}

/**
 * Chat sidebar calendar (`useTransactionsList`) + `AppLayoutSpendToolbar`
 * (summary, financial report, budget plan, budget comparison) all refresh when these keys invalidate.
 *
 * Also invalidates all account-balance-derived queries (`/accounts/...` and
 * `/transactions/accounts/...`) so the Accounts overview and Account Detail pages
 * pick up the new balance after a transaction is created or updated from any
 * transaction-writing surface (the shared transaction composer, agent tools, etc.).
 */
export async function invalidateLedgerDerivedQueries(
  queryClient: QueryClient,
  { reset = false }: { reset?: boolean } = {}
) {
  // Currency changes cannot retain totals calculated in the previous currency.
  const refresh = (filters: QueryFilters) =>
    reset ? queryClient.resetQueries(filters) : queryClient.invalidateQueries(filters)
  await Promise.all([
    refresh({ queryKey: transactionKeys.all }),
    refresh({ queryKey: subscriptionKeys.all }),
    refresh({ queryKey: installmentKeys.all }),
    refresh({ queryKey: ['/categories'] }),
    refresh({ queryKey: ['financial'] }),
    refresh({ queryKey: ['goals'] }),
    refresh({
      queryKey: getReadPaymentOccurrencesLedgersPaymentOccurrencesGetQueryKey(),
    }),
    refresh({
      queryKey: getReadUpcomingPaymentsLedgersUpcomingPaymentsGetQueryKey(),
    }),
    refresh({ queryKey: ['/budgets/plan'] }),
    refresh({ queryKey: ['/budgets/forecast'] }),
    refresh({ queryKey: ['/budgets/comparison'] }),
    refresh({
      predicate: (query) => {
        const head = query.queryKey[0]
        if (typeof head !== 'string') return false
        return (
          head === 'accounts' ||
          head.startsWith('/accounts/') ||
          head.startsWith('/transactions/accounts/')
        )
      },
    }),
  ])
}

export const financialKeys = {
  report: (months: FinancialCashFlowMonths) => ['financial', 'report', months] as const,
  categoryMatrix: (params: { months: number; tag?: string | null }) =>
    ['financial', 'category-matrix', params.months, params.tag ?? null] as const,
  overviewPeriod: (startDate: string | null, endDate: string | null) =>
    ['financial', 'overview-period', startDate, endDate] as const,
}

export type FinancialCashFlowMonths = NonNullable<FinancialReportRequest['cash_flow_months']>

/** Longest canonical metrics window supported by financial report. */
export const OVERVIEW_CASH_FLOW_MONTHS: FinancialCashFlowMonths = 12

export function overviewPeriodQueryOptions(startDate: string, endDate: string) {
  return {
    queryKey: financialKeys.overviewPeriod(startDate, endDate),
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      overviewPeriodFinancialOverviewPeriodGet(
        { start_date: startDate, end_date: endDate },
        { signal }
      ),
    staleTime: 5 * 60_000,
  }
}

/** Canonical Overview read: actual positions, exact flows, and their comparisons. */
export function useOverviewPeriod(
  startDate: string | undefined,
  endDate: string | undefined,
  enabled = true
) {
  return useQuery({
    ...(startDate && endDate
      ? overviewPeriodQueryOptions(startDate, endDate)
      : {
          queryKey: financialKeys.overviewPeriod(null, null),
          queryFn: () => Promise.reject(new Error('Overview period requires both date bounds')),
        }),
    enabled: enabled && Boolean(startDate && endDate),
    placeholderData: keepPreviousData,
  })
}

/**
 * Fetch transactions with pagination and optional date filtering.
 */
type TransactionsListQueryParams = {
  subscriptionId?: string
  installmentId?: string
  accountId?: string
  allPages?: boolean
  page?: number
  limit?: number
  startDate?: string
  endDate?: string
  tag?: TransactionFilterParam
  rootCategoryId?: string
  categoryId?: TransactionFilterParam
  tagOperator?: TransactionFilterOperator
  categoryOperator?: TransactionFilterOperator
  includeDescendants?: boolean
  enabled?: boolean
}

export function transactionsListQueryOptions(params: TransactionsListQueryParams = {}) {
  // Backend max limit is 500 (higher for date-filtered monthly views)
  const {
    page = 1,
    limit = 50,
    accountId,
    subscriptionId,
    installmentId,
    startDate,
    endDate,
    tag,
    categoryId,
    rootCategoryId,
    tagOperator = 'any',
    categoryOperator = 'any',
    includeDescendants = true,
  } = params

  return {
    queryKey: transactionKeys.list(params),
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const searchParams = new URLSearchParams({
        page: String(page),
        limit: String(Math.min(limit, 500)), // Respect backend max
      })
      if (startDate) searchParams.set('start_date', startDate)
      if (subscriptionId) searchParams.set('subscription_id', subscriptionId)
      if (installmentId) searchParams.set('installment_id', installmentId)
      if (accountId) searchParams.set('account_id', accountId)
      if (rootCategoryId) searchParams.set('root_category_id', rootCategoryId)
      if (endDate) searchParams.set('end_date', endDate)
      appendRepeatedFilter(searchParams, 'tag', tag, { dropAll: true })
      if (tagOperator === 'not') searchParams.set('tag_operator', tagOperator)
      if (appendRepeatedFilter(searchParams, 'category_id', categoryId)) {
        searchParams.set('include_descendants', String(includeDescendants))
      }
      if (categoryOperator === 'not') {
        searchParams.set('category_operator', categoryOperator)
      }

      const result = await customFetch<TransactionListResponse>(
        `/transactions/list?${searchParams.toString()}`,
        {
          method: 'GET',
          signal,
        }
      )
      if (!params.allPages) return result
      const transactions = [...result.transactions]
      let nextPage = result.page + 1
      while (transactions.length < result.total) {
        searchParams.set('page', String(nextPage++))
        const next = await customFetch<TransactionListResponse>(
          `/transactions/list?${searchParams.toString()}`,
          { method: 'GET', signal }
        )
        if (next.transactions.length === 0) break
        transactions.push(...next.transactions)
      }
      return { ...result, transactions }
    },
    staleTime: 30_000, // 30 seconds
  }
}

export function useTransactionsList(params: TransactionsListQueryParams = {}) {
  return useQuery({
    ...transactionsListQueryOptions(params),
    enabled: params.enabled ?? true,
    // Never show the previous account's rows when switching account-scoped reads.
    placeholderData:
      params.accountId || params.subscriptionId || params.installmentId
        ? undefined
        : keepPreviousData,
  })
}

/** Paginated history sharing the canonical transaction transport and invalidation. */
export function transactionsInfiniteListQueryOptions(
  params: Omit<TransactionsListQueryParams, 'page' | 'allPages'> = {}
) {
  return infiniteQueryOptions({
    queryKey: [...transactionKeys.list(params), 'infinite'],
    initialPageParam: 1,
    queryFn: ({ pageParam, signal }) =>
      transactionsListQueryOptions({ ...params, page: pageParam }).queryFn({
        signal,
      }),
    getNextPageParam: (lastPage) =>
      lastPage.transactions.length > 0 && lastPage.page * lastPage.limit < lastPage.total
        ? lastPage.page + 1
        : undefined,
    enabled: params.enabled ?? true,
    staleTime: 30_000,
  })
}

export function useTransactionsInfiniteList(
  params: Omit<TransactionsListQueryParams, 'page' | 'allPages'> = {}
) {
  return useInfiniteQuery(transactionsInfiniteListQueryOptions(params))
}

/**
 * Fetch the category x month matrix for the Accounts overview.
 */
export function categoryMatrixQueryOptions(
  params: { months?: number; tag?: string | null; enabled?: boolean } = {}
) {
  const { months = 12, tag, enabled = true } = params
  const tagNorm = tag != null && String(tag).trim() !== '' ? String(tag).trim() : undefined

  return {
    queryKey: financialKeys.categoryMatrix({ months, tag: tagNorm ?? null }),
    enabled,
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      financialCategoryMatrixFinancialCategoryMatrixGet({ months, tag: tagNorm }, { signal }),
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  }
}

export function useCategoryMatrix(params: Parameters<typeof categoryMatrixQueryOptions>[0] = {}) {
  return useQuery(categoryMatrixQueryOptions(params))
}

export function transactionSummaryQueryOptions(
  params: {
    accountId?: string
    startDate?: string
    endDate?: string
    tag?: TransactionFilterParam
    categoryId?: TransactionFilterParam
    tagOperator?: TransactionFilterOperator
    categoryOperator?: TransactionFilterOperator
    enabled?: boolean
  } = {}
) {
  const {
    accountId,
    startDate,
    endDate,
    tag,
    categoryId,
    tagOperator = 'any',
    categoryOperator = 'any',
    enabled = true,
  } = params

  return {
    queryKey: transactionKeys.summary({
      accountId,
      startDate,
      endDate,
      tag,
      categoryId,
      tagOperator,
      categoryOperator,
    }),
    enabled,
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const searchParams = new URLSearchParams()
      if (accountId) searchParams.set('account_id', accountId)
      if (startDate) searchParams.set('start_date', startDate)
      if (endDate) searchParams.set('end_date', endDate)
      appendRepeatedFilter(searchParams, 'tag', tag, { dropAll: true })
      appendRepeatedFilter(searchParams, 'category_id', categoryId)
      if (tagOperator === 'not') searchParams.set('tag_operator', tagOperator)
      if (categoryOperator === 'not') {
        searchParams.set('category_operator', categoryOperator)
      }

      const query = searchParams.toString()
      return customFetch<TransactionSummaryResponse>(
        query ? `/transactions/summary?${query}` : '/transactions/summary',
        { method: 'GET', signal }
      )
    },
    placeholderData: accountId ? undefined : keepPreviousData,
    staleTime: 30_000,
  }
}

export function useTransactionSummary(
  params: Parameters<typeof transactionSummaryQueryOptions>[0] = {}
) {
  return useQuery(transactionSummaryQueryOptions(params))
}

type TransactionCategoryBreakdownQueryParams = {
  startDate?: string
  endDate?: string
  tag?: string
  enabled?: boolean
}

function transactionCategoryBreakdownQueryOptions(
  params: TransactionCategoryBreakdownQueryParams = {}
) {
  const { startDate, endDate, tag } = params

  return {
    queryKey: transactionKeys.categoryBreakdown({ startDate, endDate, tag }),
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const searchParams = new URLSearchParams()
      if (startDate) searchParams.set('start_date', startDate)
      if (endDate) searchParams.set('end_date', endDate)
      if (tag && tag !== 'all') searchParams.set('tag', tag)

      const query = searchParams.toString()
      return customFetch<TransactionCategoryBreakdownResponse>(
        query ? `/transactions/category-breakdown?${query}` : '/transactions/category-breakdown',
        { method: 'GET', signal }
      )
    },
    staleTime: 30_000,
  }
}

export function useTransactionCategoryBreakdown(
  params: TransactionCategoryBreakdownQueryParams = {}
) {
  return useQuery({
    ...transactionCategoryBreakdownQueryOptions(params),
    enabled: params.enabled ?? true,
    placeholderData: keepPreviousData,
  })
}

/** Warm Overview metrics for a preset range. */
export async function prefetchOverviewRangeData(
  queryClient: QueryClient,
  { startDate, endDate }: { startDate: string; endDate: string }
) {
  await queryClient.prefetchQuery(overviewPeriodQueryOptions(startDate, endDate))
}

export function useFinancialReport(
  { cashFlowMonths = 3, enabled = true }: { cashFlowMonths?: FinancialCashFlowMonths; enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: financialKeys.report(cashFlowMonths),
    queryFn: ({ signal }) => financialReportFinancialReportPost({ cash_flow_months: cashFlowMonths }, { signal }),
    enabled,
    staleTime: 5 * 60_000,
  })
}

/**
 * Fetch one account identity catalogue shared by all transaction pickers.
 */
export function useTransactionAccounts(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: transactionKeys.accounts,
    enabled: options?.enabled ?? true,
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const { accounts } = await customFetch<AllAccountsResponse>('/transactions/accounts/all', {
        method: 'GET',
        signal,
      })
      return { source_accounts: accounts, destination_accounts: accounts }
    },
    staleTime: 5 * 60_000, // 5 minutes (accounts don't change often)
  })
}

/** Model-assisted suggestions constrained by canonical ledger choices. */
export function useBookkeepingSuggestions({
  query,
  amount,
  type,
  enabled = true,
}: {
  query: string
  amount: number | null
  type: TransactionType
  enabled?: boolean
}) {
  const queryKey = [...transactionKeys.all, 'suggest-defaults', query, amount, type] as const
  return useQuery({
    queryKey,
    enabled: enabled && type !== 'transfer' && query.trim().length > 0,
    queryFn: ({ signal }) =>
      suggestTransactionDefaultsTransactionsSuggestDefaultsPost(
        { query: query.trim(), amount, transaction_type: type },
        { signal }
      ),
    retry: false,
    staleTime: 60_000,
  })
}

/**
 * Create a new transaction.
 */
export function useCreateTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (request: TransactionCreateRequest) =>
      customFetch<TransactionCreateResponse>('/transactions', {
        method: 'POST',
        body: request,
      }),
    onSuccess: () => {
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}

/**
 * Update an existing transaction.
 */
export function useUpdateTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ id, ...request }: Partial<TransactionCreateRequest> & { id: string }) =>
      customFetch<TransactionCreateResponse>(`/transactions/${id}`, {
        method: 'PUT',
        body: request,
      }),
    onSuccess: () => {
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}

/**
 * Parse natural language into structured transaction data.
 */
export function useParseTransaction() {
  return useMutation({
    mutationFn: async (params: { text: string }) =>
      customFetch<TransactionParseResponse>('/transactions/parse', {
        method: 'POST',
        body: { text: params.text },
      }),
  })
}

/**
 * Delete a transaction.
 */
export function useDeleteTransaction() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (
      transaction: Pick<TransactionResponse, 'id' | 'journal_entry_id' | 'description'>
    ) => {
      const { id, journal_entry_id: revision } = transaction
      if (!revision) throw new Error('Reload the transaction before deleting it.')
      const response = await customFetch<TransactionDeleteResponse>(
        `/transactions/${encodeURIComponent(id)}?expected_journal_entry_id=${encodeURIComponent(revision)}`,
        { method: 'DELETE' }
      )
      if (!response.success) throw new Error(response.message || 'Could not delete transaction.')
      return { ...response, journal_entry_id: revision }
    },
    onSuccess: (response, transaction) => {
      const revision = response.journal_entry_id
      showTransactionDeletedToast(transaction.description, async () => {
        await undoDeletedTransaction(transaction.id, revision)
        void invalidateLedgerDerivedQueries(queryClient).catch(() => {
          toast.warning('Transaction restored; reload to refresh the ledger.')
        })
      })
      void invalidateLedgerDerivedQueries(queryClient)
    },
  })
}

export async function undoDeletedTransaction(
  transactionId: string,
  journalEntryId: string
): Promise<void> {
  const response = await customFetch<TransactionCreateResponse>(
    `/transactions/${encodeURIComponent(transactionId)}/restore`,
    { method: 'POST', body: { expected_journal_entry_id: journalEntryId } }
  )
  if (!response.success) throw new Error(response.message || 'Could not restore transaction.')
}

/** Void only the journal revision produced by the creation being undone. */
export async function undoCreatedTransaction(
  transactionId: string,
  journalEntryId: string
): Promise<void> {
  const response = await customFetch<TransactionDeleteResponse>(
    `/transactions/${encodeURIComponent(transactionId)}?expected_journal_entry_id=${encodeURIComponent(journalEntryId)}`,
    { method: 'DELETE' }
  )
  if (!response.success) throw new Error(response.message || 'Could not undo transaction')
}

/** Restore a reviewed transaction snapshot only if its approved revision is still current. */
export async function undoUpdatedTransaction(
  transactionId: string,
  journalEntryId: string,
  before: Record<string, unknown>,
  changedFields: string[]
): Promise<void> {
  const patch = Object.fromEntries(changedFields.map((field) => [field, before[field]]))
  const response = await customFetch<TransactionCreateResponse>(
    `/transactions/${encodeURIComponent(transactionId)}`,
    {
      method: 'PUT',
      body: { ...patch, expected_journal_entry_id: journalEntryId },
    }
  )
  if (!response.success) throw new Error(response.message || 'Could not undo transaction update')
}
