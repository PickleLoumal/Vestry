import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useMutation, useQuery } from '@tanstack/react-query'
import { customFetch } from './fetcher'
import type {
  BudgetAllocationStatistics,
  BudgetCategoryForecast,
  BudgetHistoryQueryScope,
  BudgetPlanPaceHealth,
  BudgetPlanProgress,
  BudgetPlanQueryScope,
  BudgetPlanSubcategorySpend,
} from './generated/model'

export type BudgetPlanSaveScope = 'this_month' | 'from_month'
export type BudgetPlanSourceType = 'override' | 'template' | 'assumed' | 'empty'

export type BudgetPlanCategoryItem = {
  category_id: string
  category_name: string
  allocated_amount: number
  spent: number
  remaining: number
  utilization_pct: number
  allocation_pct: number
  period_daily_budget_amount: number
  daily_budget_amount: number
  forecast?: BudgetCategoryForecast | null
  allocation_stats?: BudgetAllocationStatistics | null
  subcategories?: BudgetPlanSubcategorySpend[]
}

export type BudgetPlanTagItem = {
  forecast?: BudgetCategoryForecast | null
  tag: string
  allocated_amount: number
  spent: number
  remaining: number
  utilization_pct: number
  allocation_pct: number
  period_daily_budget_amount: number
  daily_budget_amount: number
  allocation_stats?: BudgetAllocationStatistics | null
}

export type BudgetHealth = BudgetPlanPaceHealth

export type BudgetPlanPace = {
  health?: BudgetHealth
  status: 'on_pace' | 'reserve' | 'deficit' | 'past' | 'future' | 'no_budget'
  expected_amount: number
  expected_pct: number
  actual_pct: number
  delta_pct: number
  reserve_amount: number
  deficit_amount: number
  expected_basis: 'planned' | 'historical_blend'
  historical_blend_weight: number
  projected_month_end_amount: number | null
  projected_remaining_spend: number
  headroom_ratio: number | null
  eta_date: string | null
  eta_status: string
  eta_basis: 'actual' | 'historical' | 'current_rate' | 'none'
  projection_method: 'historical' | 'current_rate'
  historical_risk_pct: number | null
  historical_risk_band: 'low' | 'watch' | 'high' | 'critical' | null
  historical_sample_count: number
  historical_expected_sample_count: number
  historical_expected_required_sample_count: number
  historical_required_sample_count: number
  historical_effective_sample_count: number
  historical_window_months: number
  historical_projected_p25_amount: number | null
  historical_projected_p50_amount: number | null
  historical_projected_p75_amount: number | null
  historical_eta_date: string | null
  historical_unavailable_reason: string | null
}

type BudgetPlanIdentity = {
  issues: string[]
  query_scope: BudgetPlanQueryScope
  scope_fingerprint: string
  source_revision: string | null
  ledger_id: string
  timezone: string
  month: string
}

export type BudgetPlanResponse = BudgetPlanIdentity & {
  availability: 'available'
  unavailable_reason: null
  source_revision: string
  source_type: Exclude<BudgetPlanSourceType, 'empty'>
  effective_month: string
  total_amount: number
  currency: string
  allocated_amount: number
  tag_allocated_amount: number
  unallocated_amount: number
  spent: number
  remaining: number
  utilization_pct: number
  period_start: string
  period_end: string
  as_of_date: string
  period_day_count: number
  elapsed_day_count: number
  remaining_day_count: number
  period_daily_budget_amount: number
  daily_budget_amount: number
  pace: BudgetPlanPace
  progress?: BudgetPlanProgress | null
  categories: BudgetPlanCategoryItem[]
  leaf_allocations: Array<{
    category_id: string
    parent_category_id: string
    name: string
    amount: number
  }>
  tags: BudgetPlanTagItem[]
}

export type BudgetPlanUnavailable = BudgetPlanIdentity & {
  availability: 'unavailable'
  unavailable_reason: 'no_effective_plan'
  source_revision: null
  source_type: 'empty'
  effective_month: null
}

export type BudgetPlanReadResult = BudgetPlanResponse | BudgetPlanUnavailable

export type BudgetHistoryPoint = {
  month: string
  spent: number
  total_amount: number
  utilization_pct: number
  currency: string
  source_type: Exclude<BudgetPlanSourceType, 'empty'>
  source_revision: string
  period_state: 'current' | 'complete'
}

export type BudgetHistoryResponse = {
  query_scope: BudgetHistoryQueryScope
  scope_fingerprint: string
  ledger_id: string
  timezone: string
  start_month: string
  end_month: string
  as_of_date: string
  points: BudgetHistoryPoint[]
}

export type BudgetPlanSaveRequest = {
  scope: BudgetPlanSaveScope
  month: string
  total_amount: number
  currency: string
  allocations: Array<{
    category_id: string
    amount: number
  }>
  tag_allocations: Array<{
    tag: string
    amount: number
  }>
}

export function getBudgetPlanQueryKey(
  month: string,
  asOfDate: string,
  assumeTotal?: number | null
) {
  return ['/budgets/plan', month, asOfDate, assumeTotal ?? null] as const
}

export function getBudgetHistoryQueryKey(
  startMonth: string,
  endMonth: string,
  asOfDate: string,
  assumeTotal: number
) {
  return ['/budgets/plan/history', startMonth, endMonth, asOfDate, assumeTotal] as const
}

function localIsoDate(value = new Date()): string {
  return getLocalDateKey(value, Intl.DateTimeFormat().resolvedOptions().timeZone)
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

export function getBudgetHistory(
  startMonth: string,
  endMonth: string,
  asOfDate: string,
  options: RequestInit & { assumeTotal: number }
) {
  const { assumeTotal, ...requestInit } = options
  const query = new URLSearchParams({
    start_month: `${startMonth}-01`,
    end_month: `${endMonth}-01`,
    as_of_date: asOfDate,
    assume_total: String(assumeTotal),
  })
  return customFetch<BudgetHistoryResponse>(`/budgets/plan/history?${query.toString()}`, {
    ...requestInit,
    method: 'GET',
  })
}

export function saveBudgetPlan(payload: BudgetPlanSaveRequest, options?: RequestInit) {
  return customFetch<BudgetPlanResponse>('/budgets/plan', {
    ...options,
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    body: JSON.stringify(payload),
  })
}

export function useBudgetPlan(month: string, options?: { asOfDate?: string | null }) {
  const asOfDate = options?.asOfDate ?? localIsoDate()
  return useQuery({
    queryKey: getBudgetPlanQueryKey(month, asOfDate),
    queryFn: ({ signal }) => getBudgetPlan(month, asOfDate, { signal }),
  })
}

export function useBudgetHistory({
  startMonth,
  endMonth,
  asOfDate,
  assumeTotal,
  enabled = true,
}: {
  startMonth: string
  endMonth: string
  asOfDate: string
  assumeTotal: number
  enabled?: boolean
}) {
  return useQuery({
    queryKey: getBudgetHistoryQueryKey(startMonth, endMonth, asOfDate, assumeTotal),
    queryFn: ({ signal }) =>
      getBudgetHistory(startMonth, endMonth, asOfDate, { signal, assumeTotal }),
    enabled: enabled && Boolean(startMonth && endMonth && asOfDate),
  })
}

export function useSaveBudgetPlan() {
  return useMutation({
    mutationFn: (payload: BudgetPlanSaveRequest) => saveBudgetPlan(payload),
  })
}
