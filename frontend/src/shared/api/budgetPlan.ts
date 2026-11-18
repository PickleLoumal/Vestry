import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useMutation, useQuery } from '@tanstack/react-query'
import { customFetch } from './fetcher'
import type {
  BudgetPlanAvailable,
  BudgetPlanSaveRequest,
  BudgetPlanUnavailable,
  SpendingForecastReadResult,
} from './generated/model'
export type {
  BudgetPlanAvailable as BudgetPlanResponse,
  BudgetPlanUnavailable,
  BudgetPlanCategoryItem,
  BudgetPlanTagItem,
  BudgetForecast,
  BudgetForecastHealth as BudgetHealth,
  BudgetPlanSaveRequest,
} from './generated/model'
export type BudgetPlanReadResult = BudgetPlanAvailable | BudgetPlanUnavailable
export type BudgetPlanSaveScope = BudgetPlanSaveRequest['scope']
export type BudgetPlanSourceType =
  | BudgetPlanAvailable['source_type']
  | BudgetPlanUnavailable['source_type']

export function getBudgetPlanQueryKey(
  month: string,
  asOfDate: string,
  assumeTotal?: number | null
) {
  return ['/budgets/plan', month, asOfDate, assumeTotal ?? null] as const
}

export function getBudgetPlan(
  month: string,
  asOfDate: string,
  options?: RequestInit & { assumeTotal?: number | null }
) {
  const { assumeTotal, ...requestInit } = options ?? {}
  const query = new URLSearchParams({ month, as_of_date: asOfDate })
  if (assumeTotal != null && assumeTotal > 0) {
    query.set('assume_total', String(assumeTotal))
  }
  return customFetch<BudgetPlanReadResult>(`/budgets/plan?${query.toString()}`, {
    ...requestInit,
    method: 'GET',
  })
}

export function saveBudgetPlan(payload: BudgetPlanSaveRequest, options?: RequestInit) {
  return customFetch<BudgetPlanAvailable>('/budgets/plan', {
    ...options,
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    body: JSON.stringify(payload),
  })
}

export function useBudgetPlan(month: string, options?: { asOfDate?: string | null }) {
  const today = useLocalDateKey(useProfileTimezone())
  const asOfDate = options?.asOfDate ?? today
  return useQuery({
    queryKey: getBudgetPlanQueryKey(month, asOfDate),
    queryFn: ({ signal }) => getBudgetPlan(month, asOfDate, { signal }),
  })
}

export function useSaveBudgetPlan() {
  return useMutation({
    mutationFn: (payload: BudgetPlanSaveRequest) => saveBudgetPlan(payload),
  })
}

export function useSpendingForecast(accountId?: string) {
  const asOfDate = useLocalDateKey(useProfileTimezone())
  return useQuery({
    queryKey: ['/budgets/forecast', asOfDate, accountId ?? null],
    queryFn: ({ signal }) => {
      const query = new URLSearchParams({ as_of_date: asOfDate })
      if (accountId) query.set('account_id', accountId)
      return customFetch<SpendingForecastReadResult>(`/budgets/forecast?${query}`, { signal })
    },
  })
}
