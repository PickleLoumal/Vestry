import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'

/** Commit a category's title, chart and transactions together, using the query cache. */
export function useBudgetCategorySelection(plan: BudgetPlanResponse) {
  const client = useQueryClient()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const scope = `${plan.period_start}:${plan.period_end}:${plan.as_of_date}`
  const [pending, setPending] = useState<{ id: string; scope: string } | null>(null)
  const request = useRef(0)
  useEffect(() => {
    return () => {
      request.current += 1
    }
  }, [plan.period_start, plan.period_end, plan.as_of_date])

  const select = (id: string) => {
    const version = ++request.current
    const options = budgetPeriodTransactionsQuery(plan, id)
    const commit = () => {
      if (request.current !== version) return
      setSelectedId(id)
      setPending(null)
    }
    if (!options.enabled || client.getQueryData(options.queryKey) !== undefined) {
      commit()
      return
    }
    setPending({ id, scope })
    // Failures commit too: the selected category owns its retryable error state.
    // A late result can populate cache, but must never replace a newer selection.
    void client.ensureInfiniteQueryData(options).then(commit, commit)
  }
  return { selectedId, pendingId: pending?.scope === scope ? pending.id : null, select }
}
