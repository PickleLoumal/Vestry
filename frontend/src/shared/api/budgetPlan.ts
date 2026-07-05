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
  expected_pct: number
  actual_pct: number
  delta_pct: number
  reserve_amount: number
  deficit_amount: number
  eta_date: string | null
  eta_status: string
  historical_risk_pct: number | null
  historical_risk_band: 'low' | 'watch' | 'high' | 'critical' | null
  historical_sample_count: number
  historical_required_sample_count: number
  historical_window_months: number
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

export function getBudgetPlan(month: string, options?: RequestInit) {
  return customFetch<BudgetPlanResponse>(`/budgets/plan?month=${encodeURIComponent(month)}`, {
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
  return useQuery({
    queryKey: getBudgetPlanQueryKey(month, options?.asOfDate),
    queryFn: ({ signal }) => getBudgetPlan(month, { signal }),
  })
}

export function useSaveBudgetPlan() {
  return useMutation({
    mutationFn: (payload: BudgetPlanSaveRequest) => saveBudgetPlan(payload),
  })
}
