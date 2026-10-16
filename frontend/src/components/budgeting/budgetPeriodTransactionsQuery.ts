import { transactionsInfiniteListQueryOptions } from '@/components/transactions/api'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'

export function budgetPeriodTransactionsQuery(plan: BudgetPlanResponse, categoryId: string) {
  const endDate = plan.period_end < plan.as_of_date ? plan.period_end : plan.as_of_date
  const options = transactionsInfiniteListQueryOptions({
    rootCategoryId: categoryId,
    startDate: plan.period_start,
    endDate,
    limit: 5,
    enabled: endDate >= plan.period_start,
  })
  return { ...options, retryOnMount: false }
}
