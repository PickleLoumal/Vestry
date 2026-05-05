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
}

export type BudgetPlanTagItem = {
  tag: string
  allocated_amount: number
  spent: number
  remaining: number
  utilization_pct: number
  allocation_pct: number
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

export function getBudgetPlanQueryKey(month: string) {
  return ['/budgets/plan', month] as const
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

export function useBudgetPlan(month: string) {
  return useQuery({
    queryKey: getBudgetPlanQueryKey(month),
    queryFn: ({ signal }) => getBudgetPlan(month, { signal }),
  })
}

export function useSaveBudgetPlan() {
  return useMutation({
    mutationFn: (payload: BudgetPlanSaveRequest) => saveBudgetPlan(payload),
  })
}
