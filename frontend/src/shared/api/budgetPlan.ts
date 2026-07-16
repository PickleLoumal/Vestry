import { useMutation, useQuery } from '@tanstack/react-query'
import { customFetch } from './fetcher'

export type BudgetPlanSaveScope = 'this_month' | 'from_month'
export type BudgetPlanSourceType = 'override' | 'template' | 'empty'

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
}

export type BudgetPlanTagItem = {
  tag: string
  allocated_amount: number
  spent: number
  remaining: number
  utilization_pct: number
  allocation_pct: number
  period_daily_budget_amount: number
  daily_budget_amount: number
}

export type BudgetPlanPace = {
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

export type BudgetPlanResponse = {
  month: string
  source_type: BudgetPlanSourceType
  effective_month: string | null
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
  categories: BudgetPlanCategoryItem[]
  tags: BudgetPlanTagItem[]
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

export function getBudgetPlanQueryKey(month: string, asOfDate?: string | null) {
  return asOfDate
    ? (['/budgets/plan', month, asOfDate] as const)
    : (['/budgets/plan', month] as const)
}

function localIsoDate(value = new Date()): string {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function getBudgetPlan(month: string, asOfDate?: string | null, options?: RequestInit) {
  const query = new URLSearchParams({ month })
  if (asOfDate) query.set('as_of_date', asOfDate)
  return customFetch<BudgetPlanResponse>(`/budgets/plan?${query.toString()}`, {
    ...options,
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

export function useSaveBudgetPlan() {
  return useMutation({
    mutationFn: (payload: BudgetPlanSaveRequest) => saveBudgetPlan(payload),
  })
}
