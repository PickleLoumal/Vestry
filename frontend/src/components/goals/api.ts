import { customFetch } from '@/shared/api/fetcher'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export type GoalMetricOperator = 'gte' | 'lte' | 'eq'
export type GoalStatus = 'draft' | 'active' | 'paused' | 'completed' | 'archived'
export type GoalPriority = 'critical' | 'standard' | 'aspirational'

export type GoalMetricTarget = {
  metric_id: string
  operator: GoalMetricOperator
  target_value: number
  unit?: string | null
  label?: string | null
}

export type GoalGuardrail = GoalMetricTarget & {
  enabled?: boolean
}

export type GoalEvaluationSnapshot = {
  id?: string
  goal_id?: string
  evaluated_at?: string
  primary_metric_value?: Record<string, unknown>
  guardrail_values?: Record<string, unknown>[]
  health_score?: number | null
  status?: string
  blockers?: Record<string, unknown>[]
  quant_meta?: Record<string, unknown>
  created_at?: string
}

export type Goal = {
  id: string
  title: string
  template_id: string
  status: GoalStatus
  priority: GoalPriority
  scope_type: string
  scope_ref_id?: string | null
  scope_value?: string | null
  primary_metric?: GoalMetricTarget | null
  guardrails?: GoalGuardrail[]
  target_date?: string | null
  linked_piggy_bank_id?: string | null
  metadata?: Record<string, unknown>
  latest_snapshot?: GoalEvaluationSnapshot | null
  created_at: string
  updated_at: string
}

export type GoalListResponse = {
  goals: Goal[]
  total: number
}

export type GoalEvaluationResponse = {
  snapshots: GoalEvaluationSnapshot[]
  total: number
}

export const goalKeys = {
  all: ['goals'] as const,
  list: (activeOnly: boolean) => [...goalKeys.all, 'list', activeOnly] as const,
}

export function useGoals(activeOnly = false) {
  return useQuery({
    queryKey: goalKeys.list(activeOnly),
    queryFn: async () =>
      customFetch<GoalListResponse>(`/goals?active_only=${activeOnly ? 'true' : 'false'}`, {
        method: 'GET',
      }),
    staleTime: 0,
    refetchOnMount: 'always',
  })
}

export function useEvaluateGoals() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (body: { cash_flow_months?: number } = {}) =>
      customFetch<GoalEvaluationResponse>('/goals/evaluate', {
        method: 'POST',
        body: {
          limit: 500,
          max_pages: 10,
          cash_flow_months: body.cash_flow_months ?? 12,
          shock_income_drop_pct: 0.2,
          shock_expense_increase_pct: 0.15,
        },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: goalKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['quant'] })
    },
  })
}

export function useUpdateGoalStatus() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ goalId, status }: { goalId: string; status: GoalStatus }) =>
      customFetch<{ success: boolean; goal: Goal | null; message: string }>(
        `/goals/${encodeURIComponent(goalId)}`,
        {
          method: 'PATCH',
          body: { status },
        }
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: goalKeys.all })
    },
  })
}
